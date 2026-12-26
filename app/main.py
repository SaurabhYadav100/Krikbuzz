import asyncio, json, os, time
from collections import defaultdict
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal
import asyncpg, bcrypt, jwt
from fastapi import Depends, FastAPI, HTTPException, WebSocket
from fastapi.responses import FileResponse
from fastapi.security import HTTPBearer
from pydantic import BaseModel, Field
from . import ai, live, logic, replay

DSN = os.environ["DATABASE_URL"]
SECRET = os.environ["JWT_SECRET"]
ROOT = Path(__file__).parent.parent
db: asyncpg.Pool = None
clients = defaultdict(set)          # match_id -> {asyncio.Queue}
tasks, ai_slots = set(), asyncio.Semaphore(4)

def spawn(coro):
    t = asyncio.create_task(coro); tasks.add(t); t.add_done_callback(tasks.discard)

async def publish(con, match, msg):
    # NOTIFY reaches every app instance, after commit, in commit order.
    await con.execute("SELECT pg_notify('live',$1)", json.dumps({"m": match, **msg}))

def on_notify(_c, _p, _ch, payload):
    msg = json.loads(payload); match = msg.pop("m")
    for q in list(clients[match]):
        try: q.put_nowait(msg)
        except asyncio.QueueFull:   # slow client: drop it, it replays on reconnect
            clients[match].discard(q)
            while not q.empty(): q.get_nowait()
            q.put_nowait(None)

async def add_commentary(match, ball):
    if ai_slots.locked():
        text = ai.fallback_line(ball)
    else:
        async with ai_slots: text = await ai.commentary(ball)
    async with db.acquire() as c, c.transaction():
        await c.execute("UPDATE balls SET data=data||jsonb_build_object('commentary',$3::text) WHERE match_id=$1 AND seq=$2", match, ball["seq"], text)
        await publish(c, match, {"type":"commentary","seq":ball["seq"],"commentary":text})

async def score_over(c, match, innings, over):
    key = (match, innings, over)
    runs = await c.fetchval("SELECT sum((data->>'runs')::int) FROM balls WHERE match_id=$1 AND innings=$2 AND over_no=$3", *key)
    for p in await c.fetch("SELECT user_id,bucket FROM predictions WHERE match_id=$1 AND innings=$2 AND over_no=$3", *key):
        await c.execute("UPDATE predictions SET points=$5 WHERE match_id=$1 AND innings=$2 AND over_no=$3 AND user_id=$4",
                        *key, p["user_id"], logic.points(p["bucket"], runs))

async def deliver(match):
    async with db.acquire() as c, c.transaction():
        m = await c.fetchrow("SELECT last_seq,state FROM matches WHERE id=$1 FOR UPDATE", match)
        if not m: raise HTTPException(404, "No such match")
        ball, state = logic.bowl(json.loads(m["state"]))
        ball.update(type="ball", seq=m["last_seq"]+1, commentary=None)
        key = (match, ball["innings"], ball["over"])
        await c.execute("INSERT INTO balls VALUES($1,$2,$3,$4,$5)", match, ball["seq"], key[1], key[2], json.dumps(ball))
        await c.execute("UPDATE matches SET last_seq=$2,state=$3 WHERE id=$1", match, ball["seq"], json.dumps(state))
        if ball["over_done"]:
            await score_over(c, *key)
        await publish(c, match, ball)
    spawn(add_commentary(match, ball))
    return ball

async def simulator():
    async with db.acquire() as lock:    # only one instance bowls
        while not await lock.fetchval("SELECT pg_try_advisory_lock(42)"):
            await asyncio.sleep(3)
        spawn(live.run(db, score_over, publish, lambda m, b: spawn(add_commentary(m, b))))
        spawn(replay.run(db, score_over, publish, lambda m, b: spawn(add_commentary(m, b))))
        while True:
            started = time.monotonic()
            try: await deliver("demo")
            except Exception as e: print("simulator:", e)
            await asyncio.sleep(max(0, 2 - (time.monotonic()-started)))

@asynccontextmanager
async def lifespan(_):
    global db
    db = await asyncpg.create_pool(DSN, max_size=20)
    async with db.acquire() as c, c.transaction():
        await c.execute("SELECT pg_advisory_xact_lock(41)")
        await c.execute((ROOT/"app/schema.sql").read_text())
        await c.execute("INSERT INTO matches(id,name,state) VALUES('replay','Mumbai Mavericks vs Delhi Dynamos',$1) ON CONFLICT DO NOTHING", json.dumps(logic.new_state()))
        email, pw = os.getenv("ADMIN_EMAIL"), os.getenv("ADMIN_PASSWORD")
        if os.getenv("RESET_ON_START") == "1": #Reset on restart server
            await c.execute("DELETE FROM predictions WHERE match_id IN ('demo','replay')")
            await c.execute("DELETE FROM balls WHERE match_id IN ('demo','replay')")
            await c.execute("UPDATE matches SET state=$1 WHERE id='replay'", json.dumps(logic.new_state()))
            await c.execute("""UPDATE matches SET state='{"innings":1,"over":0}' WHERE id='replay'""")
        if email and pw:
            await c.execute("INSERT INTO users(email,pw,name,role) VALUES($1,$2,'Admin','admin') ON CONFLICT DO NOTHING", email.lower(), hashed(pw))
    listener = await asyncpg.connect(DSN)
    listener.add_termination_listener(lambda _: os._exit(1))   # restart rather than go silent
    await listener.add_listener("live", on_notify)
    sim = asyncio.create_task(simulator())
    yield
    sim.cancel(); os._exit(0)

app = FastAPI(title="Krikbuzz Live", lifespan=lifespan)

def hashed(pw): return bcrypt.hashpw(pw.encode()[:72], bcrypt.gensalt()).decode()

async def user(cred=Depends(HTTPBearer())):
    try: uid = int(jwt.decode(cred.credentials, SECRET, algorithms=["HS256"])["sub"])
    except Exception: raise HTTPException(401, "Log in again")
    u = await db.fetchrow("SELECT id,email,name,role FROM users WHERE id=$1", uid)
    if not u: raise HTTPException(401, "Log in again")
    return dict(u)

def admin(u=Depends(user)):
    if u["role"] != "admin": raise HTTPException(403, "Admins only")
    return u

def session(u):
    token = jwt.encode({"sub": str(u["id"]), "exp": int(time.time())+86400}, SECRET, algorithm="HS256")
    return {"token": token, "user": {k: u[k] for k in ("id","email","name","role")}}

class Login(BaseModel):
    email: str = Field(pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$", max_length=200)
    password: str = Field(min_length=6, max_length=72)
class Signup(Login):
    name: str = Field(min_length=1, max_length=40)
class Prediction(BaseModel):
    innings: int
    over: int = Field(ge=1, le=20)
    bucket: Literal["0-5","6-10","11+"]
class Chat(BaseModel):
    text: str = Field(min_length=1, max_length=300)
class Ask(BaseModel):
    question: str = Field(min_length=2, max_length=200)

@app.get("/")
def index(): return FileResponse(ROOT/"static/index.html")

@app.get("/api/health")
def health(): return {"status":"ok"}

@app.post("/api/auth/signup")
async def signup(b: Signup):
    try: u = await db.fetchrow("INSERT INTO users(email,pw,name) VALUES($1,$2,$3) RETURNING *", b.email.lower(), await asyncio.to_thread(hashed, b.password), b.name)
    except asyncpg.UniqueViolationError: raise HTTPException(409, "Email already registered")
    return session(u)

@app.post("/api/auth/login")
async def login(b: Login):
    u = await db.fetchrow("SELECT * FROM users WHERE email=$1", b.email.lower())
    if not u or not await asyncio.to_thread(bcrypt.checkpw, b.password.encode(), u["pw"].encode()):
        raise HTTPException(401, "Wrong email or password")
    return session(u)

@app.get("/api/matches")
async def matches():
    return {"matches": [{**dict(r), "state": json.loads(r["state"])} for r in await db.fetch("SELECT * FROM matches")]}

async def balls_since(match, since):
    return [json.loads(r["data"]) for r in await db.fetch("SELECT data FROM balls WHERE match_id=$1 AND seq>$2 ORDER BY seq", match, since)]

@app.get("/api/matches/{match}/balls")
async def balls(match: str, since: int = 0): return {"balls": await balls_since(match, since)}

@app.post("/api/matches/{match}/predictions", status_code=201)
async def predict(match: str, p: Prediction, u=Depends(user)):
    async with db.acquire() as c, c.transaction():
        raw = await c.fetchval("SELECT state FROM matches WHERE id=$1 FOR SHARE", match)
        if not raw: raise HTTPException(404, "No such match")
        s = json.loads(raw)
        if p.innings != s["innings"] or p.over != s["over"]+1:
            raise HTTPException(409, f'Only innings {s["innings"]}, over {s["over"]+1} is open')
        try: await c.execute("INSERT INTO predictions VALUES($1,$2,$3,$4,$5)", u["id"], match, p.innings, p.over, p.bucket)
        except asyncpg.UniqueViolationError: raise HTTPException(409, "You already predicted this over")
    return p

@app.get("/api/matches/{match}/leaderboard")
async def leaderboard(match: str):
    rows = await db.fetch("""SELECT u.name, coalesce(sum(p.points),0)::int points FROM predictions p JOIN users u ON u.id=p.user_id
        WHERE match_id=$1 GROUP BY u.id ORDER BY points DESC, u.id LIMIT 20""", match)
    return {"leaderboard": [dict(r) for r in rows]}

@app.get("/api/matches/{match}/chat")
async def history(match: str):
    rows = await db.fetch("SELECT c.id,u.name,c.text FROM chat c JOIN users u ON u.id=c.user_id WHERE match_id=$1 AND ok ORDER BY c.id DESC LIMIT 30", match)
    return {"messages": [dict(r) for r in rows][::-1]}

@app.post("/api/matches/{match}/chat", status_code=201)
async def chat(match: str, b: Chat, u=Depends(user)):
    async with db.acquire() as c, c.transaction():
        await c.execute("SELECT pg_advisory_xact_lock(7,$1)", u["id"])
        n = await c.fetchval("SELECT count(*) FROM chat WHERE user_id=$1 AND match_id=$2 AND at>clock_timestamp()-interval '10 seconds'", u["id"], match)
        if n >= 5: raise HTTPException(429, "Slow down: 5 messages per 10 seconds")
        mid = await c.fetchval("INSERT INTO chat(match_id,user_id,text) VALUES($1,$2,$3) RETURNING id", match, u["id"], b.text)
    if await ai.is_abusive(b.text): raise HTTPException(422, "Message blocked by moderation")
    async with db.acquire() as c, c.transaction():
        await c.execute("UPDATE chat SET ok=true WHERE id=$1", mid)
        await publish(c, match, {"type":"chat","id":mid,"name":u["name"],"text":b.text})
    return {"id": mid}

@app.post("/api/matches/{match}/ask")
async def ask(match: str, b: Ask, u=Depends(user)):
    raw = await db.fetchval("SELECT state FROM matches WHERE id=$1", match)
    if not raw: raise HTTPException(404, "No such match")
    inn = json.loads(raw)["innings"]
    data = [x for x in await balls_since(match, 0) if x["innings"] == inn]
    if not data: return {"answer": "This innings has not started, so I have no data yet."}
    bat, wkts = defaultdict(int), defaultdict(int)
    for x in data:
        bat[x["batter"]] += 0 if x["extra"] else x["runs"]
        wkts[x["bowler"]] += x["wicket"]
    what, player = await ai.intent(b.question, list(bat))
    s, last = data[-1]["score"], data[-1]["over"]
    def leaders(d, unit):
        top = max(d.values())
        return f'{", ".join(k for k in d if d[k]==top)}: {top} {unit}' if top else f"No {unit} yet"
    answers = {
        "score": lambda: f'{s["runs"]}/{s["wickets"]} after {s["overs"]} overs',
        "run_rate": lambda: f'Run rate is {s["rr"]}',
        "top_scorer": lambda: leaders(bat, "runs"),
        "top_wicket_taker": lambda: leaders(wkts, "wickets"),
        "fours": lambda: f'Fours: {sum(x["runs"]==4 for x in data)}',
        "sixes": lambda: f'Sixes: {sum(x["runs"]==6 for x in data)}',
        "last_over": lambda: f'Over {last}: {sum(x["runs"] for x in data if x["over"]==last)} runs so far',
        "player_runs": lambda: f'{player}: {bat[player]} runs' if player else "I can't tell which player you mean",
    }
    if what not in answers: return {"answer": "I can't answer that from this innings' data."}
    return {"answer": f"{answers[what]()} (innings {inn})."}

@app.post("/api/matches/{match}/simulate")
async def simulate(match: str, u=Depends(admin)): return await deliver(match)

@app.websocket("/ws")
async def ws(sock: WebSocket, matchId: str, since: int | None = None):
    await sock.accept()
    q = asyncio.Queue(maxsize=500)
    clients[matchId].add(q)          # subscribe BEFORE reading the backlog, so nothing falls in the gap
    async def send():
        start = since
        if start is None:
            start = max(0, (await db.fetchval("SELECT last_seq FROM matches WHERE id=$1", matchId) or 0) - 30)
        last = start
        for b in await balls_since(matchId, start):
            await sock.send_json(b); last = b["seq"]
        while (m := await q.get()) is not None:
            if m["type"] == "ball":
                if m["seq"] <= last: continue
                last = m["seq"]
            await sock.send_json(m)
        await sock.close(1013)
    async def receive():
        while (await sock.receive())["type"] != "websocket.disconnect": pass
    both = [asyncio.create_task(send()), asyncio.create_task(receive())]
    try: await asyncio.wait(both, return_when=asyncio.FIRST_COMPLETED)
    finally:
        clients[matchId].discard(q)
        for t in both: t.cancel()
        await asyncio.gather(*both, return_exceptions=True)

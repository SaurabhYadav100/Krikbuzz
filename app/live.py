"""Live T20 feed from Sportmonks Cricket API v2.0."""
import asyncio, json, os
import httpx

TOKEN, FIXTURE = os.getenv("SPORTMONKS_TOKEN"), os.getenv("SPORTMONKS_FIXTURE")
EVERY = max(5, int(os.getenv("LIVE_POLL", "10")))

def items(x):                       # includes may be a list or {"data": [...]}
    return x.get("data", []) if isinstance(x, dict) else x or []

def obj(x):
    x = x or {}
    return x.get("data", x)

def to_ball(raw, prev):
    """Convert one API delivery; prev is the previous ball of the same innings, or None."""
    sc = obj(raw.get("score"))
    over, n = (str(raw["ball"]).split(".") + ["0"])[:2]
    legal_ball = bool(sc.get("ball", True))
    runs = max(sc.get("runs") or 0, sc.get("noball_runs") or 0) + (sc.get("bye") or 0) + (sc.get("leg_bye") or 0)
    p = prev["score"] if prev else dict(runs=0, wickets=0, legal=0)
    legal = p["legal"] + legal_ball
    total, wkts = p["runs"] + runs, p["wickets"] + bool(sc.get("is_wicket"))
    name = lambda k: obj(raw.get(k)).get("fullname", "Unknown")
    return dict(type="ball", innings=int(str(raw.get("scoreboard", "S1"))[1:]), over=int(over)+1, ball=int(n),
                batter=name("batsman"), bowler=name("bowler"), runs=runs,
                extra=None if legal_ball else ("nb" if sc.get("noball") or sc.get("noball_runs") else "wd"),
                wicket=bool(sc.get("is_wicket")), commentary=None, over_done=legal_ball and legal % 6 == 0,
                score=dict(runs=total, wickets=wkts, legal=legal, overs=f"{legal//6}.{legal%6}",
                           rr=round(total*6/legal, 2) if legal else 0))

async def poll(db, client, score_over, publish, on_ball):
    r = await client.get(f"https://cricket.sportmonks.com/api/v2.0/fixtures/{FIXTURE}",
                         params={"api_token": TOKEN, "include": "localteam,visitorteam,balls.batsman,balls.bowler,balls.score"})
    if r.status_code != 200:
        raise RuntimeError(f"Sportmonks returned HTTP {r.status_code}")   # never log the URL: it holds the token
    data = r.json()["data"]
    title = f'{obj(data.get("localteam")).get("name","Home")} vs {obj(data.get("visitorteam")).get("name","Away")}'
    await db.execute("""INSERT INTO matches(id,name,state) VALUES('live',$1,'{"innings":1,"over":0}')
                        ON CONFLICT(id) DO UPDATE SET name=$1""", title)
    for raw in items(data.get("balls")):
        key = str(raw.get("id") or (raw.get("scoreboard"), raw.get("ball"), raw.get("batsman_id")))
        await save(db, "live", raw, key, score_over, publish, on_ball)

async def save(db, match, raw, key, score_over, publish, on_ball, over_done=None):
    """Store and broadcast one delivery once. Returns False if it was already stored."""
    async with db.acquire() as c, c.transaction():
        m = await c.fetchrow("SELECT last_seq,state FROM matches WHERE id=$1 FOR UPDATE", match)
        if await c.fetchval("SELECT 1 FROM balls WHERE match_id=$1 AND data->>'source'=$2", match, key):
            return False
        state = json.loads(m["state"])
        innings = int(str(raw.get("scoreboard", "S1"))[1:])
        prev = await c.fetchval("SELECT data FROM balls WHERE match_id=$1 AND innings=$2 ORDER BY seq DESC LIMIT 1", match, innings)
        ball = to_ball(raw, json.loads(prev) if prev else None)
        ball.update(seq=m["last_seq"]+1, source=key)
        if over_done is not None:
            ball["over_done"] = over_done
        if innings > state["innings"] and state["over"]:        # previous innings ended mid-over
            await score_over(c, match, state["innings"], state["over"])
        await c.execute("INSERT INTO balls VALUES($1,$2,$3,$4,$5)", match, ball["seq"], innings, ball["over"], json.dumps(ball))
        await c.execute("UPDATE matches SET last_seq=$2,state=$3 WHERE id=$1", match, ball["seq"],
                        json.dumps({"innings": innings, "over": ball["over"]}))
        if ball["over_done"]:
            await score_over(c, match, innings, ball["over"])
        await publish(c, match, ball)
    on_ball(match, ball)
    return True

async def run(*hooks):
    if not (TOKEN and FIXTURE):
        return
    async with httpx.AsyncClient(timeout=15) as client:
        while True:
            try: await poll(hooks[0], client, *hooks[1:])
            except Exception as e: print("live feed:", type(e).__name__, e if isinstance(e, RuntimeError) else "")
            await asyncio.sleep(EVERY)

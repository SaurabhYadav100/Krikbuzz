import json, os, uuid, asyncio, httpx, websockets

BASE = os.getenv("BASE_URL", "http://localhost:8000")

def test_contract():
    c = httpx.Client(base_url=BASE, timeout=15)
    assert c.get("/api/health").json() == {"status": "ok"}
    body = {"email": f"{uuid.uuid4().hex}@t.in", "password": "secret123", "name": "T"}
    h = {"Authorization": "Bearer " + c.post("/api/auth/signup", json=body).json()["token"]}
    assert c.post("/api/matches/demo/simulate", headers=h).status_code == 403
    codes = [c.post("/api/matches/demo/chat", json={"text": "go"}, headers=h).status_code for _ in range(6)]
    assert codes[-1] == 429

def test_50_clients_replay_in_order():
    async def one():
        url = BASE.replace("http", "ws", 1) + "/ws?matchId=demo&since=0"
        async with websockets.connect(url) as ws:
            seqs = []
            while len(seqs) < 5:
                m = json.loads(await asyncio.wait_for(ws.recv(), 10))
                if m["type"] == "ball": seqs.append(m["seq"])
            assert seqs == [1, 2, 3, 4, 5]
    async def all_(): await asyncio.gather(*[one() for _ in range(50)])
    asyncio.run(all_())

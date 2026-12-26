"""Replay a real match from a Cricsheet JSON file (cricsheet.org)."""
import asyncio, json, os
from pathlib import Path
from . import live

FILE = os.getenv("REPLAY_FILE")
EVERY = float(os.getenv("REPLAY_SECONDS", "3"))

def deliveries(data):
    """Yield (key, raw, over_done) for every delivery, super overs excluded."""
    for i, inn in enumerate((x for x in data["innings"] if not x.get("super_over")), 1):
        for o in inn["overs"]:
            legal = 0
            for k, d in enumerate(o["deliveries"]):
                extras = d.get("extras", {})
                is_legal = not ("wides" in extras or "noballs" in extras)
                out = any(not w["kind"].startswith("retired") or w["kind"] == "retired out" for w in d.get("wickets", []))
                raw = {"ball": f'{o["over"]}.{legal+1}', "scoreboard": f"S{i}",
                       "batsman": {"fullname": d["batter"]}, "bowler": {"fullname": d["bowler"]},
                       "score": {"runs": d["runs"]["total"], "ball": is_legal, "noball": int("noballs" in extras), "is_wicket": out}}
                legal += is_legal
                yield f"{i}:{o['over']}:{k}", raw, k == len(o["deliveries"])-1 and legal >= 6

async def run(db, score_over, publish, on_ball):
    if not FILE:
        return
    try:
        data = json.loads(Path(FILE).read_text(encoding="utf-8"))
        title = " vs ".join(data["info"]["teams"]) + " (replay)"
        await db.execute("""INSERT INTO matches(id,name,state) VALUES('replay',$1,'{"innings":1,"over":0}')
                            ON CONFLICT(id) DO UPDATE SET name=$1""", title)
        for key, raw, done in deliveries(data):
            if await live.save(db, "replay", raw, key, score_over, publish, on_ball, done):
                await asyncio.sleep(EVERY)
        async with db.acquire() as c, c.transaction():       # score a final unfinished over
            s = json.loads(await c.fetchval("SELECT state FROM matches WHERE id='replay' FOR UPDATE"))
            await score_over(c, "replay", s["innings"], s["over"])
    except Exception as e:
        print("replay:", type(e).__name__, e)

from app import live, replay

def test_replay_totals():
    d = lambda total, **x: {"batter": "A", "bowler": "B", "runs": {"total": total}, **x}
    balls = [d(4), d(1, extras={"wides": 1})] + [d(0)]*4 + [d(0, wickets=[{"kind": "bowled"}])]
    prev = None
    for _, raw, done in replay.deliveries({"innings": [{"overs": [{"over": 0, "deliveries": balls}]}]}):
        prev = live.to_ball(raw, prev)
    assert (prev["score"]["runs"], prev["score"]["wickets"], prev["score"]["overs"], done) == (5, 1, "1.0", True)

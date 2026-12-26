from app import live

def test_convert():
    a = live.to_ball({"ball": 0.1, "scoreboard": "S1", "score": {"runs": 4, "ball": True}}, None)
    b = live.to_ball({"ball": 0.2, "scoreboard": "S1", "score": {"runs": 1, "ball": False}}, a)
    assert (a["over"], b["score"]["runs"], b["score"]["overs"], b["extra"]) == (1, 5, "0.1", "wd")

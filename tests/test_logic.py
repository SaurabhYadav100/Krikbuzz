import random
from app import logic

def test_points():
    assert [logic.points("0-5", r) for r in (5, 6, 11)] == [10, 3, 0]

def test_overs_count_legal_balls_only():
    rng, s, legal = random.Random(1), logic.new_state(), 0
    while s["innings"] == 1:
        b, s = logic.bowl(s, rng)
        legal += not b["extra"]
        assert b["score"]["overs"] == f"{legal//6}.{legal%6}"
    assert legal == 120 or b["score"]["wickets"] == 10

import random

BAT = [["Arjun Rao","Kabir Sen","Dev Malhotra","Ishan Pillai","Rohit Nair","Sameer Khan","Vivek Das","Manav Gill","Tarun Bose","Nikhil Jain","Yash Patil"],
       ["Aarav Iyer","Farhan Ali","Gautam Roy","Harsh Vora","Jai Menon","Karan Bedi","Lokesh Shah","Mihir Dutt","Neel Kapoor","Om Reddy","Pranav Sood"]]

def new_state(innings=1):
    return dict(innings=innings, over=0, legal=0, runs=0, wickets=0, striker=0, other=1, next=2)

def bowl(s, rng=random):
    """Advance state by one delivery. Returns (ball, new_state)."""
    s = dict(s)
    bat, field = BAT[(s["innings"]-1) % 2], BAT[s["innings"] % 2]
    over, n = s["legal"]//6 + 1, s["legal"] % 6 + 1
    kind = rng.choices(["0","1","2","3","4","6","W","wd","nb"], [34,32,8,1,11,5,4,3,2])[0]
    extra = kind if kind in ("wd","nb") else None
    runs = 1 if extra else 0 if kind == "W" else int(kind)
    b = dict(innings=s["innings"], over=over, ball=n, batter=bat[s["striker"]],
             bowler=field[10 - (over-1) % 5], runs=runs, extra=extra, wicket=kind == "W")
    s["over"] = over
    s["runs"] += runs
    s["legal"] += not extra
    if b["wicket"]:
        s["wickets"] += 1
        s["striker"], s["next"] = min(s["next"], 10), s["next"] + 1
    elif not extra and runs % 2:
        s["striker"], s["other"] = s["other"], s["striker"]
    over_done = not extra and s["legal"] % 6 == 0
    if over_done:
        s["striker"], s["other"] = s["other"], s["striker"]
    ended = s["wickets"] == 10 or s["legal"] == 120
    b["over_done"] = over_done or ended
    b["score"] = dict(runs=s["runs"], wickets=s["wickets"], overs=f'{s["legal"]//6}.{s["legal"]%6}',
                      rr=round(s["runs"]*6/s["legal"], 2) if s["legal"] else 0)
    return b, new_state(s["innings"]+1) if ended else s

def bucket_index(runs):
    return 0 if runs <= 5 else 1 if runs <= 10 else 2

def points(bucket, runs):
    gap = abs(["0-5","6-10","11+"].index(bucket) - bucket_index(runs))
    return 10 if gap == 0 else 3 if gap == 1 else 0

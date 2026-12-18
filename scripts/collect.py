"""Record current wait times for Disney and Universal parks (US) from Queue-Times,
then rebuild a small summary file that the Lineworthy website reads.

Runs every 15 minutes via GitHub Actions. Python standard library only.
Data: Powered by Queue-Times.com (https://queue-times.com/).

Files it writes:
  data/daily/YYYY-MM-DD.csv  one row per ride per snapshot (UTC date). Parks with no
                             ride open (overnight) are skipped to keep files small.
  data/rides.csv             lookup table: ride_id -> park, land, ride name
  data/summary.json          small summary for the website (rebuilt every run)
"""
import csv, glob, json, os, time, urllib.request
from collections import defaultdict
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

PARKS = {
    6: ("Magic Kingdom", "Walt Disney World", "America/New_York"),
    5: ("EPCOT", "Walt Disney World", "America/New_York"),
    7: ("Hollywood Studios", "Walt Disney World", "America/New_York"),
    8: ("Animal Kingdom", "Walt Disney World", "America/New_York"),
    16: ("Disneyland", "Disneyland Resort", "America/Los_Angeles"),
    17: ("Disney California Adventure", "Disneyland Resort", "America/Los_Angeles"),
    65: ("Universal Studios Florida", "Universal Orlando", "America/New_York"),
    64: ("Islands of Adventure", "Universal Orlando", "America/New_York"),
    334: ("Epic Universe", "Universal Orlando", "America/New_York"),
    66: ("Universal Studios Hollywood", "Universal Hollywood", "America/Los_Angeles"),
}
DAILY = ["collected_utc", "park_id", "ride_id", "is_open", "wait_minutes"]
RIDES = ["ride_id", "park_id", "park", "land", "ride"]
CLIFF = 30          # minutes: where ratings drop in the review analysis
QUEUE_MIN = 10      # a ride counts as a "queue ride" if its wait ever reached this


def fetch(pid, tries=3):
    url = f"https://queue-times.com/parks/{pid}/queue_times.json"
    req = urllib.request.Request(url, headers={"User-Agent": "Lineworthy research (github.com/lineworthy/park-wait-tracker)"})
    for i in range(tries):
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return json.load(r)
        except Exception as e:
            print(f"park {pid}: attempt {i + 1} failed: {e}")
            time.sleep(5)
    return None


def collect():
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    os.makedirs("data/daily", exist_ok=True)
    rides = {}
    if os.path.exists("data/rides.csv"):
        with open("data/rides.csv", encoding="utf-8") as f:
            rides = {r["ride_id"]: r for r in csv.DictReader(f)}
    rows = []
    for pid, (pname, _, _) in PARKS.items():
        d = fetch(pid)
        if not d:
            continue
        found = [(r, l["name"]) for l in d.get("lands", []) for r in l.get("rides", [])] + [(r, "") for r in d.get("rides", [])]
        for r, land in found:
            rides[str(r["id"])] = {"ride_id": r["id"], "park_id": pid, "park": pname, "land": land, "ride": r["name"]}
        if not any(r["is_open"] for r, _ in found):
            continue  # park closed right now: skip to keep files small
        rows += [{"collected_utc": now, "park_id": pid, "ride_id": r["id"], "is_open": int(bool(r["is_open"])),
                  "wait_minutes": r["wait_time"] or 0} for r, _ in found]
    path = f"data/daily/{now[:10]}.csv"
    new = not os.path.exists(path)
    with open(path, "a", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=DAILY)
        if new:
            w.writeheader()
        w.writerows(rows)
    with open("data/rides.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=RIDES)
        w.writeheader()
        w.writerows(sorted(rides.values(), key=lambda r: (int(r["park_id"]), str(r["ride"]))))
    print(f"{now}: wrote {len(rows)} rows to {path}")
    return now


def summarize(now):
    with open("data/rides.csv", encoding="utf-8") as f:
        info = {int(r["ride_id"]): r for r in csv.DictReader(f)}
    names = {k: v["ride"] for k, v in info.items()}
    tzs = {pid: ZoneInfo(p[2]) for pid, p in PARKS.items()}
    # running totals
    snaps = defaultdict(set)                    # park -> snapshot times
    ride = defaultdict(lambda: [0, 0, 0, 0, 0])  # (park, ride) -> [seen, open, sum wait, n past cliff, max]
    hour = defaultdict(lambda: [0, 0])          # (park, ride, local hour) -> [sum, n]
    day = defaultdict(lambda: [0, 0])           # (park, ride, local date) -> [sum, n]
    wkday = defaultdict(lambda: [0, 0])         # (park, ride, weekday) -> [sum, n]
    latest = {}                                 # park -> (time, {ride: wait now, or None if closed})
    for path in sorted(glob.glob("data/daily/*.csv")):
        with open(path, encoding="utf-8") as f:
            for r in csv.DictReader(f):
                pid, rid, t = int(r["park_id"]), int(r["ride_id"]), r["collected_utc"]
                if pid not in PARKS:
                    continue
                snaps[pid].add(t)
                s = ride[(pid, rid)]
                s[0] += 1
                wv = int(float(r["wait_minutes"] or 0))
                lt = latest.get(pid)
                if lt is None or t > lt[0]:
                    latest[pid] = lt = (t, {})
                if lt[0] == t:
                    lt[1][rid] = wv if r["is_open"] == "1" else None
                if r["is_open"] != "1":
                    continue
                s[1] += 1; s[2] += wv; s[3] += wv > CLIFF; s[4] = max(s[4], wv)
                loc = datetime.strptime(t, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).astimezone(tzs[pid])
                for store, key in ((hour, loc.hour), (day, loc.strftime("%Y-%m-%d")), (wkday, loc.weekday())):
                    store[(pid, rid, key)][0] += wv
                    store[(pid, rid, key)][1] += 1
    queue = {k for k, s in ride.items() if s[4] >= QUEUE_MIN}  # skip shows, walk-throughs, closed rides

    def mean(store, pid, key):
        tot = [v for (p, r, k), v in store.items() if p == pid and k == key and (p, r) in queue]
        n = sum(v[1] for v in tot)
        return round(sum(v[0] for v in tot) / n, 1) if n else None

    parks, all_times = [], set()
    for pid, (pname, resort, tz) in PARKS.items():
        q = [(r, ride[(p, r)]) for (p, r) in queue if p == pid]
        n_open = sum(s[1] for _, s in q)
        if not n_open:
            parks.append({"id": pid, "park": pname, "resort": resort, "snapshots": len(snaps[pid])})
            continue
        all_times |= snaps[pid]
        top = sorted(q, key=lambda x: -x[1][2] / max(x[1][1], 1))
        hours = sorted({k for (p, r, k) in hour if p == pid})
        days = sorted({k for (p, r, k) in day if p == pid})
        parks.append({
            "id": pid, "park": pname, "resort": resort, "tz": tz, "snapshots": len(snaps[pid]),
            "avg_wait": round(sum(s[2] for _, s in q) / n_open, 1),
            "past_cliff": round(sum(s[3] for _, s in q) / n_open, 3),
            "by_hour": {h: mean(hour, pid, h) for h in hours},
            "by_day": {d: mean(day, pid, d) for d in days},
            "by_weekday": {w: mean(wkday, pid, w) for w in range(7) if mean(wkday, pid, w) is not None},
            "rides": [{"ride": names.get(r, str(r)), "land": info.get(r, {}).get("land", ""),
                       "avg": round(s[2] / s[1], 1), "max": s[4],
                       "past_cliff": round(s[3] / s[1], 3), "uptime": round(s[1] / s[0], 3),
                       "now": latest[pid][1].get(r) if pid in latest else None,
                       "by_hour": {h: round(v[0] / v[1]) for (p, rr, h), v in sorted(hour.items(), key=lambda x: x[0][2])
                                   if p == pid and rr == r and v[1]}}
                      for r, s in top if s[1]],
            "now_utc": latest[pid][0] if pid in latest else None,
        })
    times = sorted(all_times)
    out = {"updated_utc": now, "first_utc": times[0] if times else None, "snapshots": len(times),
           "days": len({t[:10] for t in times}), "cliff": CLIFF, "parks": parks,
           "source": "Powered by Queue-Times.com"}
    with open("data/summary.json", "w", encoding="utf-8") as f:
        json.dump(out, f, separators=(",", ":"))
    print(f"summary: {len(times)} snapshots across {out['days']} days")


if __name__ == "__main__":
    summarize(collect())

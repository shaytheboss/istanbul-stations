#!/usr/bin/env python3
"""Poll MGM automatic stations near Istanbul Airport (LTFM) and LTFM METARs.

Writes only new readings, each with the UTC time it was first seen:
  data/YYYY-MM-DD/mgm.csv    first_seen_utc,istno,name,obs_utc,temp_c,raw
  data/YYYY-MM-DD/metar.csv  first_seen_utc,obs_utc,temp_c,raw
  data/stations.json         station list from MGM + the picked stations
  data/status.json           last poll time and errors
"""
import csv, json, math, os, subprocess, sys, time, urllib.parse, urllib.request
from datetime import datetime, timezone

LTFM = (41.2753, 28.7519)
N_STATIONS = int(os.environ.get("N_STATIONS", "8"))
POLL_SEC = int(os.environ.get("POLL_SEC", "120"))
DURATION_MIN = float(os.environ.get("DURATION_MIN", "345"))
COMMIT_EVERY_MIN = float(os.environ.get("COMMIT_EVERY_MIN", "20"))
MGM = "https://servis.mgm.gov.tr/web"
HDR = {
    "Origin": "https://www.mgm.gov.tr",
    "Referer": "https://www.mgm.gov.tr/",
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120 Safari/537.36",
    "Accept": "application/json, text/plain, */*",
}


def now():
    return datetime.now(timezone.utc)


def get_json(url, headers=None, timeout=25):
    req = urllib.request.Request(url, headers=headers or {})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def dist_km(a, b):
    la1, lo1, la2, lo2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 6371 * 2 * math.asin(math.sqrt(h))


def discover():
    url = MGM + "/merkezler/ililcesi?il=" + urllib.parse.quote("İstanbul")
    lst = get_json(url, HDR)
    cands = {}
    for m in lst:
        ist = m.get("sondurumIstNo")
        lat, lon = m.get("enlem"), m.get("boylam")
        if not ist or lat is None or lon is None:
            continue
        d = dist_km(LTFM, (float(lat), float(lon)))
        if ist not in cands or d < cands[ist]["km"]:
            cands[ist] = {"istno": ist, "name": m.get("ilce") or m.get("il"), "lat": lat, "lon": lon,
                          "alt": m.get("yukseklik"), "km": round(d, 2), "merkezId": m.get("merkezId")}
    picked = sorted(cands.values(), key=lambda c: c["km"])[:N_STATIONS]
    os.makedirs("data", exist_ok=True)
    with open("data/stations.json", "w") as f:
        json.dump({"fetched_utc": now().isoformat(), "picked": picked, "all": lst}, f, ensure_ascii=False, indent=1)
    return picked


def append(path, header, row):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    new = not os.path.exists(path)
    with open(path, "a", newline="") as f:
        w = csv.writer(f)
        if new:
            w.writerow(header)
        w.writerow(row)


def load_seen():
    seen_mgm, seen_metar = set(), set()
    for day in sorted(os.listdir("data"))[-3:] if os.path.isdir("data") else []:
        p = os.path.join("data", day)
        if not os.path.isdir(p):
            continue
        for fn, s, key in (("mgm.csv", seen_mgm, lambda r: (r["istno"], r["obs_utc"])),
                           ("metar.csv", seen_metar, lambda r: r["raw"])):
            fp = os.path.join(p, fn)
            if os.path.exists(fp):
                with open(fp) as f:
                    for r in csv.DictReader(f):
                        s.add(key(r))
    return seen_mgm, seen_metar


def poll_mgm(st, seen, errors):
    t = now()
    try:
        data = get_json(MGM + "/sondurumlar?istno=" + str(st["istno"]), HDR)
    except Exception as e:
        errors.append(f"{t.isoformat()} mgm {st['istno']}: {e}")
        return
    if isinstance(data, dict):
        data = [data]
    for d in data:
        obs = d.get("veriZamani")
        key = (str(st["istno"]), str(obs))
        if not obs or key in seen:
            continue
        seen.add(key)
        append(f"data/{t:%Y-%m-%d}/mgm.csv", ["first_seen_utc", "istno", "name", "obs_utc", "temp_c", "raw"],
               [t.strftime("%Y-%m-%dT%H:%M:%SZ"), st["istno"], st["name"], obs, d.get("sicaklik"),
                json.dumps(d, ensure_ascii=False, separators=(",", ":"))])


def poll_metar(seen, errors):
    t = now()
    try:
        data = get_json("https://aviationweather.gov/api/data/metar?ids=LTFM&format=json&hours=3",
                        {"User-Agent": "istanbul-stations-research"})
    except Exception as e:
        errors.append(f"{t.isoformat()} metar: {e}")
        return
    for d in sorted(data or [], key=lambda x: x.get("obsTime") or 0):
        raw = d.get("rawOb")
        if not raw or raw in seen:
            continue
        seen.add(raw)
        obs = d.get("obsTime")
        obs_iso = datetime.fromtimestamp(obs, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ") if isinstance(obs, (int, float)) else obs
        append(f"data/{t:%Y-%m-%d}/metar.csv", ["first_seen_utc", "obs_utc", "temp_c", "raw"],
               [t.strftime("%Y-%m-%dT%H:%M:%SZ"), obs_iso, d.get("temp"), raw])


def commit(msg):
    sh = lambda *a: subprocess.run(a, capture_output=True, text=True)
    sh("git", "add", "data")
    if sh("git", "diff", "--cached", "--quiet").returncode == 0:
        return
    sh("git", "commit", "-q", "-m", msg)
    for _ in range(5):
        if sh("git", "push", "-q").returncode == 0:
            return
        sh("git", "pull", "-q", "--rebase")
        time.sleep(5)


def main():
    start = time.time()
    errors = []
    try:
        stations = discover()
    except Exception as e:
        errors.append(f"{now().isoformat()} discover: {e}")
        stations = json.load(open("data/stations.json"))["picked"] if os.path.exists("data/stations.json") else []
    print("stations:", json.dumps(stations, ensure_ascii=False))
    seen_mgm, seen_metar = load_seen()
    last_commit = time.time()
    polls = 0
    while True:
        for st in stations:
            poll_mgm(st, seen_mgm, errors)
        poll_metar(seen_metar, errors)
        polls += 1
        errors = errors[-50:]
        with open("data/status.json", "w") as f:
            json.dump({"last_poll_utc": now().isoformat(), "polls_this_run": polls, "run_started_utc":
                       datetime.fromtimestamp(start, timezone.utc).isoformat(), "stations": len(stations),
                       "recent_errors": errors[-15:]}, f, indent=1)
        if errors:
            print(errors[-1], flush=True)
        elapsed = (time.time() - start) / 60
        if time.time() - last_commit >= COMMIT_EVERY_MIN * 60 or elapsed >= DURATION_MIN:
            commit(f"data {now():%Y-%m-%d %H:%M}Z")
            last_commit = time.time()
        if elapsed >= DURATION_MIN:
            break
        time.sleep(POLL_SEC)


if __name__ == "__main__":
    main()

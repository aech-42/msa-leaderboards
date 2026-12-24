#!/usr/bin/env python3
"""
Monthly updater for the MotorStorm Apocalypse leaderboards viewer.

What it does, in order:
  1. Loads one small page from joban123's site and reads its "last change" stamp.
     If nothing changed since the last run, it stops there (1 request).
  2. Otherwise it reads, politely (one page every few seconds):
       - the 455 time trial boards (35 tracks x 13 vehicles)
       - the history pages of only the racers whose times changed
       - olympics, hardcore (35 tracks + overall) and race boards
  3. Rebuilds the JSON files the website reads and writes them to docs/.

If any page cannot be read after retries, the run stops and leaves the old data alone.

Settings (environment variables):
  MSA_CONTACT   required. An email address, sent in the User-Agent so the site owner can reach you.
  MSA_DELAY     seconds between requests (default 3).
  MSA_BASE      site address (default https://banzhaf.chickenkiller.com/).
  MSA_MAX_HISTORY  most racers whose history is refreshed per run (default 200).
Use --force to run even if the last-change stamp has not moved.
"""
import argparse, datetime as dt, json, os, pathlib, random, re, sys, time
import requests
from bs4 import BeautifulSoup

ROOT = pathlib.Path(__file__).resolve().parent.parent
RAW = ROOT / "data" / "raw.json"
OUT = ROOT / "docs"
BASE = os.environ.get("MSA_BASE", "https://banzhaf.chickenkiller.com/")
DELAY = float(os.environ.get("MSA_DELAY", "3"))
MAX_HISTORY = int(os.environ.get("MSA_MAX_HISTORY", "200"))
NT, NV = 35, 13


class Abort(Exception):
    pass


# ---------------------------------------------------------------- reading pages
class Fetcher:
    def __init__(self, contact):
        self.s = requests.Session()
        self.s.headers["User-Agent"] = (
            "MSA-Leaderboard-Viewer/1.0 (monthly read-only update with permission of the site owner; contact: %s)" % contact)
        self.last = 0.0
        self.count = 0
        self.bytes = 0

    def get(self, params):
        wait = DELAY + random.uniform(0, DELAY / 3) - (time.time() - self.last)
        if wait > 0:
            time.sleep(wait)
        err = None
        for attempt in range(3):
            try:
                r = self.s.get(BASE + "mainframe.php", params=params, timeout=30)
                self.last = time.time()
                if r.status_code == 200:
                    self.count += 1
                    self.bytes += len(r.content)
                    r.encoding = "utf-8"
                    return r.text
                err = "HTTP %s" % r.status_code
                if r.status_code in (429, 503):
                    ra = r.headers.get("Retry-After", "")
                    time.sleep(min(int(ra) if ra.isdigit() else 60 * (attempt + 1), 300))
                else:
                    time.sleep(10 * (attempt + 1))
            except requests.RequestException as e:
                err = str(e)
                self.last = time.time()
                time.sleep(10 * (attempt + 1))
        raise Abort("could not read %s (%s)" % (params, err))


# ---------------------------------------------------------------- parsing
def cell_info(td):
    img = td.find("img")
    a = td.find("a")
    return {"t": td.get_text("").strip(), "cc": (img.get("alt") or "").strip() if img else "",
            "a": a.get_text("").strip() if a else ""}


def table_rows(html):
    """Every table row that has at least 3 data cells, as a list of {t, cc, a} dicts."""
    soup = BeautifulSoup(html, "lxml")
    out = []
    for tr in soup.find_all("tr"):
        tds = tr.find_all("td", recursive=False)
        if len(tds) >= 3:
            out.append([cell_info(td) for td in tds])
    return out


def parse_cs(txt):
    m = re.fullmatch(r"(?:(\d+):)?(\d+):(\d{2})\.(\d{2})", txt.strip())
    if not m:
        raise ValueError("bad time %r" % txt)
    h, mi, s, c = int(m[1] or 0), int(m[2]), int(m[3]), int(m[4])
    return ((h * 60 + mi) * 60 + s) * 100 + c


def parse_diff(txt):
    """'n/a' -> None; '-0.15 s' -> -15; '+1:02.33 s' -> 6233 (centiseconds)."""
    txt = txt.strip()
    if txt.lower() == "n/a":
        return None
    m = re.fullmatch(r"([+-]?)\s*([\d:.]+)\s*s?", txt)
    if not m:
        raise ValueError("bad difference %r" % txt)
    parts = re.split(r"[:.]", m[2])
    cc = int(parts[-1].ljust(2, "0")[:2])
    nums = [int(x) for x in parts[:-1]]
    secs = 0
    for x in nums:
        secs = secs * 60 + x
    v = secs * 100 + cc
    return -v if m[1] == "-" else v


def parse_ep(txt):
    return int(dt.datetime.strptime(txt.strip(), "%Y-%m-%d %H:%M:%S").replace(tzinfo=dt.timezone.utc).timestamp())


def last_change(html):
    m = re.search(r"Last change from (\d{4}-\d\d-\d\d \d\d:\d\d:\d\d) \(TA\)", html)
    return m[1] if m else None


def board(html, with_vehicle=True):
    """Rows of a leaderboard page -> list of dicts."""
    out = []
    for c in table_rows(html):
        if not c[0]["t"].isdigit():
            continue
        if with_vehicle and len(c) >= 6:
            out.append(dict(pos=int(c[0]["t"]), name=c[1]["a"] or c[1]["t"], cc=c[2]["cc"], veh=c[3]["t"],
                            cs=parse_cs(c[4]["t"]), ep=parse_ep(c[5]["t"]), when=c[5]["t"]))
        elif not with_vehicle and len(c) >= 5:
            out.append(dict(pos=int(c[0]["t"]), name=c[1]["a"] or c[1]["t"], cc=c[2]["cc"], veh="",
                            cs=parse_cs(c[3]["t"]), ep=parse_ep(c[4]["t"]), when=c[4]["t"]))
    return out


def history_rows(html, tracks, vehicles):
    out = []
    ti = {n: i for i, n in enumerate(tracks)}
    vi = {n: i for i, n in enumerate(vehicles)}
    for c in table_rows(html):
        if len(c) < 5 or c[0]["t"] not in ti or c[1]["t"] not in vi:
            continue
        out.append((ti[c[0]["t"]], vi[c[1]["t"]], parse_cs(c[2]["t"]), parse_diff(c[3]["t"]), parse_ep(c[4]["t"])))
    return out


def olympics_rows(html):
    return [[c[0]["t"], c[1]["t"], c[2]["t"], c[3]["t"], c[4]["t"]] for c in table_rows(html)
            if c[0]["t"].isdigit() and len(c) >= 5]


# ---------------------------------------------------------------- derived data
def derive(raw):
    """Everything the site needs that can be worked out from the boards already read."""
    cb = raw["classBoards"]
    # best time per racer per track, across vehicles
    tb = {}
    for t in range(1, NT + 1):
        best = {}
        for v in range(1, NV + 1):
            for r, cs, ep in cb.get("%d_%d" % (t, v), []):
                if r not in best or (cs, ep) < (best[r][1], best[r][2]):
                    best[r] = (v - 1, cs, ep)
        tb[str(t)] = sorted(([r, x[0], x[1], x[2]] for r, x in best.items()), key=lambda x: (x[2], x[3]))
    raw["trackBoards"] = tb
    # one row per time: racer, vehicle, track, class position, time, class best, when
    pt = []
    for k, l in cb.items():
        t, v = map(int, k.split("_"))
        for i, (r, cs, ep) in enumerate(l):
            pt.append([r, v - 1, t - 1, i + 1, cs, l[0][1], ep])
    pt.sort(key=lambda x: (x[0], x[1], x[2]))
    raw["playerTA"] = pt
    # overall ranking: racers with a time on every track
    tot, cnt, last = {}, {}, {}
    for t in range(1, NT + 1):
        for r, v, cs, ep in tb[str(t)]:
            tot[r] = tot.get(r, 0) + cs
            cnt[r] = cnt.get(r, 0) + 1
            last[r] = max(last.get(r, 0), ep)
    raw["overallTA"] = sorted(([r, tot[r], last[r]] for r in tot if cnt[r] == NT), key=lambda x: (x[1], x[2]))
    # hardcore, per racer
    hp = []
    for t, l in raw["hardcoreTracks"].items():
        for pos, r, cs, ep in l:
            hp.append([r, int(t) - 1, pos, cs, l[0][2], ep])
    hp.sort(key=lambda x: (x[0], x[1]))
    raw["hardcorePlayers"] = hp
    # online race with perks: fast boards come from the per-vehicle boards
    rv = raw["raceVehicle"]
    N, B = rv["n"], rv["b"]
    head = "Apocalypse Fastest Online Offline Laps with Perks without Perks Racetimes for All Vehicles per Track on %s Summed"
    per = {}
    for t in range(1, NT + 1):
        for v in range(1, NV + 1):
            for r, cs, d in B.get("%d_%d" % (t, v), []):
                c = per.setdefault(r, {}).get(t)
                if c is None or cs < c[0]:
                    per[r][t] = (cs, v - 1, d)
    for t in range(1, NT + 1):
        rows = sorted(((N[r], p[t]) for r, p in per.items() if t in p), key=lambda x: (x[1][0], x[1][2]))
        if rows:
            raw["race"]["YY_fast_%d" % t] = {"head": head % raw["tracks"][t - 1], "rows": [
                [str(i + 1), n, "", raw["vehicles"][x[1]], fmt_cs(x[0]), x[2]] for i, (n, x) in enumerate(rows)]}
        else:
            raw["race"].pop("YY_fast_%d" % t, None)
    rows = []
    for r, p in per.items():
        if len(p) == NT:
            rows.append((N[r], sum(x[0] for x in p.values()), max(x[2] for x in p.values())))
    rows.sort(key=lambda x: (x[1], x[2]))
    if rows:
        raw["race"]["YY_fast_all"] = {"head": head % "All Tracks", "rows": [
            [str(i + 1), n, "", fmt_cs(s), d] for i, (n, s, d) in enumerate(rows)]}
    else:
        raw["race"].pop("YY_fast_all", None)
    return raw


def fmt_cs(cs):
    t, s = cs % 100, cs // 100
    h, s = divmod(s, 3600)
    m, sec = divmod(s, 60)
    return ("%d:%02d" % (h, m) if h else str(m)) + ":%02d.%02d" % (sec, t)


def site_files(raw):
    j = lambda o: json.dumps(o, ensure_ascii=False, separators=(",", ":"))
    core = {k: raw[k] for k in ("meta", "tracks", "vehicles", "names", "countries", "overallTA", "olympics",
                                "hardcoreOverall", "hardcoreTracks", "race")}
    return {
        "core.json": j(core),
        "boards.json": j({"trackBoards": raw["trackBoards"], "classBoards": raw["classBoards"]}),
        "results.json": j(raw["playerTA"]),
        "history.json": j(raw["history"]),
        "hardcore_players.json": j(raw["hardcorePlayers"]),
        "race_vehicle.json": j(raw["raceVehicle"]),
    }


def write_site(raw):
    OUT.mkdir(exist_ok=True)
    for name, text in site_files(raw).items():
        (OUT / name).write_text(text, encoding="utf-8")


# ---------------------------------------------------------------- collecting
def collect(prev, f, log):
    tracks, vehicles = prev["tracks"], prev["vehicles"]
    names = list(prev["names"])
    nidx = {n: i for i, n in enumerate(names)}
    countries = dict(prev["countries"])

    def rid(n, cc=""):
        if n not in nidx:
            nidx[n] = len(names)
            names.append(n)
        if cc:
            countries[n] = cc
        return nidx[n]

    raw = {"tracks": tracks, "vehicles": vehicles}

    # time trial: one page per track and vehicle
    class_b = {}
    for t in range(1, NT + 1):
        for v in range(1, NV + 1):
            rows = board(f.get({"msa_fastest": 1, "ms": "a", "vehicles": v, "tracks": t}))
            if rows:
                class_b["%d_%d" % (t, v)] = [[rid(r["name"], r["cc"]), r["cs"], r["ep"]] for r in rows]
        log("time trial boards: track %d of %d" % (t, NT))
    raw["classBoards"] = class_b

    # history, only for racers whose times changed
    def sig(cb):
        s = {}
        for k, l in cb.items():
            for r, cs, ep in l:
                s.setdefault(r, set()).add((k, cs, ep))
        return s
    old_names = prev["names"]
    old = {old_names[r]: v for r, v in sig(prev["classBoards"]).items()}
    new = {names[r]: v for r, v in sig(class_b).items()}
    have_hist = {old_names[x[0]] for x in prev["history"]}
    todo = [n for n in new if old.get(n) != new[n] or n not in have_hist]
    todo += [n for n in prev.get("meta", {}).get("historyPending", []) if n in new and n not in todo]
    todo = list(dict.fromkeys(todo))
    pending = todo[MAX_HISTORY:]
    todo = todo[:MAX_HISTORY]
    raw["_pending"] = pending
    log("history pages to refresh: %d (%d left for next time)" % (len(todo), len(pending)))
    fresh = {}
    for i, n in enumerate(todo):
        html = f.get({"msa_player_ta_diff": 1, "ms": "a", "player": n, "vip": n,
                      "vehicles": ",".join(map(str, range(1, NV + 1))), "tracks": ",".join(map(str, range(1, NT + 1)))})
        fresh[n] = history_rows(html, tracks, vehicles)
        if (i + 1) % 10 == 0:
            log("history pages: %d of %d" % (i + 1, len(todo)))
    keep = {}
    for r, ti, vi, cs, diff, ep in prev["history"]:
        keep.setdefault(old_names[r], []).append((ti, vi, cs, diff, ep))
    keep.update(fresh)
    hist = []
    for n in sorted(keep, key=lambda n: rid(n)):
        for ti, vi, cs, diff, ep in keep[n]:
            hist.append([rid(n), ti, vi, cs, diff, ep])
    raw["history"] = hist

    raw["olympics"] = olympics_rows(f.get({"msa_fastest_olympics": 1, "ms": "a"}))
    log("olympics done")

    # hardcore
    rows = board(f.get({"msa_hardcore": 1, "ms": "a"}), with_vehicle=False)
    raw["hardcoreOverall"] = [[r["pos"], rid(r["name"], r["cc"]), r["cs"], r["ep"]] for r in rows]
    ht = {}
    for t in range(1, NT + 1):
        rows = board(f.get({"msa_hardcore": 1, "ms": "a", "tracks": t}), with_vehicle=False)
        ht[str(t)] = [[r["pos"], rid(r["name"], r["cc"]), r["cs"], r["ep"]] for r in rows]
    raw["hardcoreTracks"] = ht
    log("hardcore done")

    # races: other modes come as ready-made boards
    race = {}
    for on, pk in (("N", "N"), ("N", "Y"), ("Y", "N")):
        for t in list(range(1, NT + 1)) + [None]:
            p = {"msa_fastest_r": 1, "ms": "a", "laps": 3}
            if on == "Y":
                p["online"] = "Y"
            if pk == "Y":
                p["perks"] = "Y"
            if t:
                p["tracks"] = t
            html = f.get(p)
            rows = board(html, with_vehicle=bool(t))
            if rows:
                head = "Apocalypse Fastest Online Offline Laps with Perks without Perks Racetimes for All Vehicles per Track on %s Summed" % (tracks[t - 1] if t else "All Tracks")
                for r in rows:
                    rid(r["name"], r["cc"])
                race["%s%s_fast_%s" % (on, pk, t or "all")] = {"head": head, "rows": [
                    [str(r["pos"]), r["name"], "", r["veh"], fmt_cs(r["cs"]), r["when"]] if t else
                    [str(r["pos"]), r["name"], "", fmt_cs(r["cs"]), r["when"]] for r in rows]}
        log("race boards (online=%s perks=%s) done" % (on, pk))
    raw["race"] = race

    # online with perks, per vehicle
    rn, rb = [], {}
    ridx = {}
    for t in range(1, NT + 1):
        for v in range(1, NV + 1):
            rows = board(f.get({"msa_all_r": 1, "ms": "a", "online": "Y", "perks": "Y", "laps": 3,
                                "tracks": t, "vehicles": v}), with_vehicle=False)
            if rows:
                lst = []
                for r in rows:
                    if r["name"] not in ridx:
                        ridx[r["name"]] = len(rn)
                        rn.append(r["name"])
                    rid(r["name"], r["cc"])
                    lst.append([ridx[r["name"]], r["cs"], r["when"][:10]])
                rb["%d_%d" % (t, v)] = lst
        log("online race boards: track %d of %d" % (t, NT))
    raw["raceVehicle"] = {"n": rn, "b": rb}

    raw["names"] = names
    raw["countries"] = countries
    return derive(raw)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--force", action="store_true", help="run even if the last-change stamp has not moved")
    ap.add_argument("--rebuild-only", action="store_true", help="rebuild docs/*.json from data/raw.json, no web requests")
    a = ap.parse_args()
    prev = json.loads(RAW.read_text(encoding="utf-8"))
    if a.rebuild_only:
        write_site(derive(prev))
        print("rebuilt docs/ from data/raw.json")
        return 0
    contact = os.environ.get("MSA_CONTACT", "").strip()
    if not contact:
        print("Set MSA_CONTACT to your email address first. It is sent in the User-Agent so the site owner can reach you.")
        return 2
    log = lambda s: print(time.strftime("%H:%M:%S"), s, flush=True)
    f = Fetcher(contact)
    try:
        stamp = last_change(f.get({"msa_all": 1, "ms": "a"}))
        if not stamp:
            raise Abort("could not find the last-change stamp on the site, so the page layout may have changed")
        if stamp == prev["meta"].get("sourceLastChange") and not a.force:
            log("no change since %s, nothing to do (1 page read)" % stamp)
            return 0
        raw = collect(prev, f, log)
    except Abort as e:
        print("STOPPED, data left as it was:", e)
        return 1
    # sanity checks before replacing anything
    checks = [(len(raw["classBoards"]) >= 0.9 * len(prev["classBoards"]), "far fewer time trial boards than before"),
              (len(raw["names"]) >= len(prev["names"]), "racer list shrank"),
              (len(raw["history"]) >= 0.9 * len(prev["history"]), "history shrank a lot")]
    bad = [m for ok, m in checks if not ok]
    if bad:
        print("STOPPED, data left as it was:", "; ".join(bad))
        return 1
    raw["meta"] = {"collected": dt.date.today().isoformat(),
                   "source": "banzhaf.chickenkiller.com (joban123 MotorStorm Apocalypse site)",
                   "epoch": "unix seconds UTC; times in centiseconds",
                   "sourceLastChange": stamp}
    raw["meta"]["historyPending"] = raw.pop("_pending", [])
    RAW.write_text(json.dumps(raw, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    write_site(raw)
    log("done: %d pages, %.1f MB read" % (f.count, f.bytes / 1e6))
    return 0


if __name__ == "__main__":
    sys.exit(main())

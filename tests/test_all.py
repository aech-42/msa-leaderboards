"""Run with:  python tests/test_all.py   (no network needed)"""
import copy, importlib, json, os, pathlib, sys, tempfile
ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "update"))
sys.path.insert(0, str(ROOT / "tests"))
os.environ["MSA_DELAY"] = "0"
os.environ["MSA_CONTACT"] = "tester@example.com"
import msa_update as m
from fake_site import Site

ok = True
def check(name, cond, extra=""):
    global ok
    ok &= bool(cond)
    print(("PASS " if cond else "FAIL ") + name + (" " + str(extra) if extra and not cond else ""))

# ---- small parsers
check("time parsing", [m.parse_cs(x) for x in ("0:41.93", "30:33.19", "1:35:47.77")] == [4193, 183319, 574777])
check("difference parsing", [m.parse_diff(x) for x in ("n/a", "-0.15 s", "+1:02.33 s", "-12.5 s")] == [None, -15, 6233, -1250])
check("date parsing (UTC)", m.parse_ep("2014-03-14 16:38:17") == 1394815097)
page = ('<table><tr><th>POSITION</th><th>RACER</th></tr><tr class="recent"><td>1</td><td align="left"><a href="x">Mr_Nimrod</a></td>'
        '<td align="left"><img src="i" title="Spain" alt="es"></td><td>Rally Car</td><td>0:41.93</td><td>2014-03-14 16:38:17</td></tr></table>')
b = m.board(page)
check("board row", b == [dict(pos=1, name="Mr_Nimrod", cc="es", veh="Rally Car", cs=4193, ep=1394815097, when="2014-03-14 16:38:17")], b)

# ---- the derived data matches what the site uses today
raw = json.loads((ROOT / "data" / "raw.json").read_text(encoding="utf-8"))
base = copy.deepcopy(raw)
for k in ("trackBoards", "playerTA", "overallTA", "hardcorePlayers"):
    base.pop(k, None)
d = m.derive(copy.deepcopy(base))
orig = json.loads((ROOT / "docs" / "boards.json").read_text(encoding="utf-8")) if (ROOT / "docs" / "boards.json").exists() else None
check("overall ranking derived from boards", d["overallTA"] == raw["overallTA"])
check("track boards derived from class boards", d["trackBoards"] == raw["trackBoards"])

# ---- whole run against the stand-in site, only some racers changed
cur = copy.deepcopy(raw)
site = Site(cur, "2026-12-22 01:17:20")
os.environ["MSA_BASE"] = site.serve()
importlib.reload(m)
tmp = pathlib.Path(tempfile.mkdtemp())
m.RAW = tmp / "raw.json"
m.OUT = tmp / "docs"
# the "old" data: one racer's times and history removed, so they look changed
old = copy.deepcopy(raw)
victim = "Mr_Nimrod"
vi = old["names"].index(victim)
for k in list(old["classBoards"]):
    old["classBoards"][k] = [e for e in old["classBoards"][k] if e[0] != vi]
old["history"] = [h for h in old["history"] if h[0] != vi]
old["meta"]["sourceLastChange"] = "2026-11-01 00:00:00"
m.RAW.write_text(json.dumps(old), encoding="utf-8")
sys.argv = ["msa_update.py"]
code = m.main()
check("run finished", code == 0, code)
new = json.loads(m.RAW.read_text(encoding="utf-8"))
hist_req = [q for q in site.requests if "msa_player_ta_diff" in q]
no_hist = {raw["names"][r] for k in raw["classBoards"] for r, _, _ in raw["classBoards"][k]} - {raw["names"][h[0]] for h in raw["history"]}
asked = {q["player"][0] for q in hist_req}
check("history fetched only for the changed racer (and racers with no history yet)", asked == {victim} | no_hist, (asked, no_hist))
check("class boards equal the site", new["classBoards"] == raw["classBoards"])
check("history equal the site", sorted(map(tuple, new["history"]), key=str) == sorted(map(tuple, raw["history"]), key=str))
check("hardcore equal", new["hardcoreTracks"] == raw["hardcoreTracks"] and new["hardcoreOverall"] == raw["hardcoreOverall"])
check("olympics equal", new["olympics"] == raw["olympics"])
check("online race boards equal", new["raceVehicle"]["b"] == raw["raceVehicle"]["b"] and new["raceVehicle"]["n"] == raw["raceVehicle"]["n"])
other = [k for k in raw["race"] if not k.startswith("YY")]
check("other race modes equal", all(new["race"].get(k) == raw["race"][k] for k in other) and
      not [k for k in new["race"] if not k.startswith("YY") and k not in raw["race"]])
check("countries equal", new["countries"] == raw["countries"])
extra = new["names"][len(raw["names"]):]
race_only = {r[1] for v in raw["race"].values() for r in v["rows"]} | set(raw["raceVehicle"]["n"])
check("racer list keeps its order, only race-only racers are added", new["names"][:len(raw["names"])] == raw["names"] and set(extra) <= race_only, extra)
check("site files written", all((m.OUT / f).exists() for f in ("core.json", "boards.json", "results.json", "history.json", "hardcore_players.json", "race_vehicle.json")))
check("identifies itself", all("tester@example.com" in a for a in site.agents), site.agents)
n1 = len(site.requests)
check("about 1,070 pages for a full run", 1000 < n1 < 1200, n1)
# second run, nothing changed
site.requests.clear()
code = m.main()
check("unchanged site costs one page", code == 0 and len(site.requests) == 1, len(site.requests))
# site stalls: a page that fails stops the run and keeps old data
before = m.RAW.read_text(encoding="utf-8")
site.stamp = "2027-01-01 00:00:00"
orig_page = site.page
def broken(q):
    if "msa_hardcore" in q and q.get("tracks") == ["7"]:
        raise RuntimeError("boom")
    return orig_page(q)
site.page = broken
m.Fetcher.get.__defaults__
import time as _t
_sleep = _t.sleep
_t.sleep = lambda s: None
code = m.main()
_t.sleep = _sleep
check("a failing page stops the run and keeps the old data", code == 1 and m.RAW.read_text(encoding="utf-8") == before, code)
print("\nALL PASSED" if ok else "\nSOME FAILED")
sys.exit(0 if ok else 1)

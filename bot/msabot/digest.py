"""Posts a short 'what changed' summary to Discord after the leaderboard data has been updated.

It compares the data files from before the update (the last commit) with the new ones, so it needs no
state of its own. It only ever reads data and posts one message (or two), and a failure here never
stops the data update: the workflow step is allowed to fail.

    python -m msabot.digest --new docs --old git:HEAD            # post it
    python -m msabot.digest --new docs --old git:HEAD --dry-run  # just print it
"""
import json
import os
import subprocess
import sys

from .parse import fmt_cs
from .site import CAP_CS, drop_glitches, parse_time

MAX_LINES = 12   # lines per section before "...and N more"
LIMIT = 1850


def load(src, name):
    """src is a folder, or 'git:<rev>' for the committed version of docs/<name>. None if it isn't there."""
    if src.startswith("git:"):
        try:
            out = subprocess.run(["git", "show", "%s:docs/%s" % (src[4:], name)], capture_output=True, check=True)
            return json.loads(out.stdout)
        except Exception:
            return None
    path = os.path.join(src, name)
    if not os.path.exists(path):
        return None
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _top_tracks(core, boards):
    """{track: (name, cs, vehicle)} the fastest time on each track in any vehicle."""
    out = {}
    for t, rows in boards["trackBoards"].items():
        rows = [r for r in rows if r[2] != CAP_CS]
        if rows:
            r = rows[0]
            out[int(t)] = (core["names"][r[0]], r[2], core["vehicles"][r[1]])
    return out


def _top_classes(core, boards):
    out = {}
    for k, rows in boards["classBoards"].items():
        rows = [r for r in rows if r[1] != CAP_CS]
        if rows:
            t, v = k.split("_")
            out[(int(t), int(v))] = (core["names"][rows[0][0]], rows[0][1])
    return out


def _all_class_times(core, boards):
    out = {}
    for k, rows in boards["classBoards"].items():
        t, v = k.split("_")
        for r in rows:
            if r[1] != CAP_CS:
                out[(int(t), int(v), core["names"][r[0]].lower())] = r[1]
    return out


def _top10(core, boards):
    out = {}
    for t, rows in boards["trackBoards"].items():
        rows = [r for r in rows if r[2] != CAP_CS]
        out[int(t)] = [core["names"][r[0]] for r in rows[:10]]
    return out


def _top_race(core):
    """{track: (name, cs, vehicle)} for online 3-lap races with perks, glitches left out."""
    out = {}
    for k, d in core.get("race", {}).items():
        if not k.startswith("YY_fast_"):
            continue
        rows = []
        for row in d["rows"]:
            cs = parse_time(row[4])
            if cs is not None and cs != CAP_CS:
                rows.append((row[1], cs, row[3]))
        rows = drop_glitches(rows)
        if rows:
            out[int(k.rsplit("_", 1)[1])] = min(rows, key=lambda r: r[1])
    return out


def _top_hardcore(core):
    out = {}
    for t, rows in core.get("hardcoreTracks", {}).items():
        rows = [r for r in rows if r[2] != CAP_CS]
        if rows:
            r = rows[0]
            out[int(t)] = (core["names"][r[1]] if isinstance(r[1], int) else str(r[1]), r[2])
    return out


def _beaten(old, new):
    """Entries whose holder or time changed to something faster (or a brand new entry)."""
    out = []
    for k, n in new.items():
        o = old.get(k)
        if o is None or n[1] < o[1] or (n[1] == o[1] and n[0].lower() != o[0].lower()):
            out.append((k, o, n))
    return out


def compare(old_core, old_boards, new_core, new_boards):
    tracks, vehicles = new_core["tracks"], new_core["vehicles"]
    c = {"tracks": tracks, "vehicles": vehicles}
    # records on a track in any vehicle
    ot, nt = _top_tracks(old_core, old_boards), _top_tracks(new_core, new_boards)
    c["track_records"] = _beaten(ot, nt)
    # class records, not repeating the track records above
    low = [v.lower() for v in vehicles]
    tr_keys = {(k, low.index(n[2].lower()) + 1) for k, o, n in c["track_records"]}
    oc, nc = _top_classes(old_core, old_boards), _top_classes(new_core, new_boards)
    c["class_records"] = [x for x in _beaten(oc, nc) if x[0] not in tr_keys]
    c["race_records"] = _beaten(_top_race(old_core), _top_race(new_core))
    c["hardcore_records"] = _beaten(_top_hardcore(old_core), _top_hardcore(new_core))
    # new drivers, improved times, new top-10 entries
    old_names = {n.lower() for n in old_core["names"]}
    c["new_drivers"] = [n for n in new_core["names"] if n.lower() not in old_names]
    ot_, nt_ = _all_class_times(old_core, old_boards), _all_class_times(new_core, new_boards)
    c["improved"] = sum(1 for k, v in nt_.items() if k not in ot_ or v < ot_[k])
    o10, n10 = _top10(old_core, old_boards), _top10(new_core, new_boards)
    c["top10"] = [(t, name, n10[t].index(name) + 1) for t in sorted(n10) for name in n10[t]
                  if name not in o10.get(t, []) and o10.get(t) and n10[t].index(name) > 0]
    # overall leader (total time across all 35 tracks)
    def lead(core):
        o = core.get("overallTA") or []
        return (core["names"][o[0][0]], o[0][1]) if o else None
    c["leader"] = (lead(old_core), lead(new_core))
    return c


def _short(name, n=22):
    return name if len(name) <= n else name[: n - 1] + "…"


def _lines(title, items, fmt):
    if not items:
        return []
    out = ["**%s**" % title] + ["- " + fmt(x) for x in items[:MAX_LINES]]
    if len(items) > MAX_LINES:
        out.append("- …and %d more" % (len(items) - MAX_LINES))
    return out + [""]


def format_digest(c, collected="", site_url=""):
    """Returns a list of messages (empty when nothing changed)."""
    T, V = c["tracks"], c["vehicles"]
    lines = []

    def was(o):
        return " (was %s by %s)" % (fmt_cs(o[1]), _short(o[0])) if o else ""

    lines += _lines("New track records (any vehicle)", c["track_records"], lambda x: "%s: **%s** %s in a %s%s" % (
        T[x[0] - 1], _short(x[2][0]), fmt_cs(x[2][1]), x[2][2], was(x[1])))
    lines += _lines("New vehicle records", c["class_records"], lambda x: "%s · %s: **%s** %s%s" % (
        T[x[0][0] - 1], V[x[0][1] - 1], _short(x[2][0]), fmt_cs(x[2][1]), was(x[1])))
    lines += _lines("New 3-lap records (online, with perks)", c["race_records"], lambda x: "%s: **%s** %s in a %s%s" % (
        T[x[0] - 1], _short(x[2][0]), fmt_cs(x[2][1]), x[2][2], was(x[1])))
    lines += _lines("New hardcore records", c["hardcore_records"], lambda x: "%s: **%s** %s%s" % (
        T[x[0] - 1], _short(x[2][0]), fmt_cs(x[2][1]), was(x[1])))
    lines += _lines("New in the top 10", c["top10"], lambda x: "**%s** is #%d on %s" % (_short(x[1]), x[2], T[x[0] - 1]))
    ol, nl = c["leader"]
    if nl and ol and nl[0].lower() != ol[0].lower():
        lines += ["**New overall leader**", "- **%s** (%s across all 35 tracks), ahead of %s" % (
            _short(nl[0]), fmt_cs(nl[1]), _short(ol[0])), ""]
    bits = []
    if c["improved"]:
        bits.append("%d new or improved time%s" % (c["improved"], "" if c["improved"] == 1 else "s"))
    if c["new_drivers"]:
        bits.append("%d new driver%s" % (len(c["new_drivers"]), "" if len(c["new_drivers"]) == 1 else "s"))
    if bits:
        lines += ["**In total:** " + ", ".join(bits), ""]
    if not any(l.strip() for l in lines):
        return []
    head = "**Route 666 leaderboard update**%s\n\n" % (" (data from %s)" % collected if collected else "")
    foot = "[See the leaderboards](<%s>)" % site_url if site_url.startswith("http") else ""
    msgs, cur = [], head
    for ln in lines + [foot]:
        if len(cur) + len(ln) + 1 > LIMIT:
            msgs.append(cur.rstrip())
            cur = "(continued)\n"
        cur += ln + "\n"
    msgs.append(cur.rstrip())
    return [m for m in msgs if m.strip()]


def main(argv=None):
    argv = argv if argv is not None else sys.argv[1:]
    get = lambda flag, default: argv[argv.index(flag) + 1] if flag in argv else default
    new_dir, old_src = get("--new", "docs"), get("--old", "git:HEAD")
    dry = "--dry-run" in argv
    nc, nb, oc, ob = load(new_dir, "core.json"), load(new_dir, "boards.json"), load(old_src, "core.json"), load(old_src, "boards.json")
    if not (nc and nb):
        print("No new data found, nothing to post.")
        return 0
    if not (oc and ob):
        print("No earlier data to compare with, nothing to post.")
        return 0
    if oc.get("meta", {}).get("collected") == nc.get("meta", {}).get("collected") and oc["names"] == nc["names"] \
            and oc.get("overallTA") == nc.get("overallTA"):
        print("The data did not change, nothing to post.")
        return 0
    site_url = os.environ.get("SITE_URL", "")
    msgs = format_digest(compare(oc, ob, nc, nb), nc.get("meta", {}).get("collected", ""), site_url)
    if not msgs:
        print("Nothing worth posting.")
        return 0
    if dry:
        print("\n\n----\n\n".join(msgs))
        return 0
    if os.environ.get("DIGEST_ENABLED", "true").strip().lower() in ("0", "false", "no", "off"):
        print("The digest is switched off (DIGEST_ENABLED=false).")
        return 0
    token = os.environ.get("DISCORD_TOKEN", "")
    raw = os.environ.get("DIGEST_CHANNEL_ID") or os.environ.get("CHANNEL_ID") or os.environ.get("CHANNEL_IDS") or ""
    channels = [c for c in raw.replace(",", " ").split() if c]
    if not token or not channels:
        print("No DISCORD_TOKEN or channel set, so the digest was not posted.")
        return 0
    from .discord_api import DiscordAPI
    for ch in channels:
        try:
            api = DiscordAPI(token, ch)
            for m in msgs:
                api.send(m)
            print("Posted the digest in channel", ch)
        except Exception as e:
            print("::warning::Could not post the digest in channel %s: %s" % (ch, e))
    return 0


if __name__ == "__main__":
    sys.exit(main())

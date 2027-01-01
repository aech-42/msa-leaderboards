"""Keeps one pinned '3 laps' message up to date in a Discord channel, next to the records and activity messages.

Recent uploads, empty boards, new records and the most active drivers on the online 3-lap boards with
perks, the only ones that have a full board for every vehicle (race_vehicle.json). Each driver is on a
board once, with their best time, so 'uploads' are times that are now a driver's best on that board.
'The last 30 days' end at the newest time in that file.

    python -m msabot.laps_board --new docs            # post or edit it
    python -m msabot.laps_board --new docs --dry-run  # just print it
"""
import datetime
import json
import os
import random
import sys

from .digest import load
from .parse import fmt_cs
from .site import drop_glitches
from .records_board import channel_ids, publish_all, add_art, _gap

MARK = "Route 666 3 laps board"
MIN_LAP_CS = 6000      # no 3-lap race is under a minute (the fastest real ones are about 1:47)
WINDOW_DAYS = 30


def _day(s):
    try:
        return datetime.date.fromisoformat(str(s)[:10])
    except ValueError:
        return None


def _nice(d):
    return d.strftime("%-d %b")


def build(core, rv, site_url=""):
    tracks, vehicles, names = core["tracks"], core["vehicles"], rv["n"]
    boards = {}
    for k, rows in (rv.get("b") or {}).items():
        t, v = k.split("_")
        rows = [(r[0], r[1], _day(r[2])) for r in rows if _day(r[2]) and r[1] >= MIN_LAP_CS]
        rows = drop_glitches(rows)     # and a leading time under half of the next driver's is a glitch too
        if rows:
            boards[(int(t), int(v))] = sorted(rows, key=lambda r: r[1])
    every = [(t, v) for t in range(1, len(tracks) + 1) for v in range(1, len(vehicles) + 1)]
    empty = [c for c in every if c not in boards]
    newest = max((r[2] for rows in boards.values() for r in rows), default=None)
    cut = newest - datetime.timedelta(days=WINDOW_DAYS) if newest else None
    label = lambda t, v: "**%s** · %s" % (tracks[t - 1], vehicles[v - 1])
    fields = []

    # recent uploads: the newest times that are now somebody's best on a board
    flat = [(r[2], t, v, r) for (t, v), rows in boards.items() for r in rows]
    flat.sort(key=lambda x: (x[0], -x[3][1]), reverse=True)
    if flat:
        recent = flat[:6]
        lines = ["%s: %s by %s (%s)" % (label(t, v), fmt_cs(r[1]), names[r[0]], _nice(d)) for d, t, v, r in recent]
        n30 = sum(1 for x in flat if x[0] >= cut)
        fields.append({"name": "Recent uploads", "value": "\n".join(lines)
                       + "\n%d times set in the last %d days." % (n30, WINDOW_DAYS), "inline": False})

    # new records: boards whose fastest time is new. Boards that got their very first time are counted apart.
    newrec, firsts = [], 0
    for (t, v), rows in boards.items():
        if rows[0][2] >= cut:
            if len(rows) > 1:
                newrec.append((rows[0][2], t, v, rows[0], rows[1]))
            else:
                firsts += 1
    newrec.sort(key=lambda x: (x[0], -x[3][1]), reverse=True)
    lines = ["%s: %s by %s, %s ahead of %s (%s)" % (label(t, v), fmt_cs(r[1]), names[r[0]], _gap(second[1] - r[1]), names[second[0]], _nice(d))
             for d, t, v, r, second in newrec[:5]]
    if len(newrec) > 5:
        lines.append("and %d more new records." % (len(newrec) - 5))
    if not newrec:
        lines.append("No board has a new fastest time in the last %d days." % WINDOW_DAYS)
    if firsts:
        lines.append("%d boards got their first time ever." % firsts)
    fields.append({"name": "New records", "value": "\n".join(lines), "inline": False})

    # empty boards: the count and a few to fill, the same few all week
    if empty:
        rnd = random.Random("%s:%s" % (MARK, newest))
        pick = sorted(rnd.sample(empty, min(5, len(empty))))
        per = {}
        for t, v in empty:
            per[t] = per.get(t, 0) + 1
        worst = max(per, key=lambda t: (per[t], -t))
        fields.append({"name": "Empty boards", "value": "**%d** of %d boards have no time yet. Most empty track: **%s** (%d of %d).\nSome to fill:\n%s"
                       % (len(empty), len(every), tracks[worst - 1], per[worst], len(vehicles),
                          "\n".join(label(t, v) for t, v in pick)), "inline": False})
    else:
        fields.append({"name": "Empty boards", "value": "Every board has a time.", "inline": False})

    # most active drivers in the window
    cnt = {}
    for d, t, v, r in flat:
        if d >= cut:
            cnt[r[0]] = cnt.get(r[0], 0) + 1
    top = sorted(cnt, key=lambda n: (-cnt[n], names[n].lower()))[:5]
    if top:
        medal = ["🥇", "🥈", "🥉", "4.", "5."]
        fields.append({"name": "Most active drivers", "value": "\n".join("%s **%s** · %d times" % (medal[i], names[n], cnt[n]) for i, n in enumerate(top)), "inline": False})

    e = {"title": "Route 666 3 laps", "color": 0xE8651A,
         "description": "Online 3-lap races with perks, one best time per driver on each track and vehicle. The last %d days end at %s, the newest time."
                        % (WINDOW_DAYS, newest.strftime("%-d %b %Y") if newest else "today"),
         "fields": fields,
         "footer": {"text": "%s · data collected %s" % (MARK, (core.get("meta") or {}).get("collected", "?"))}}
    if site_url:
        e["url"] = site_url
    # a photo of the track with the newest record, else the newest upload
    add_art(e, site_url, newrec[0][1] if newrec else (flat[0][1] if flat else None))
    return e


def main(argv=None):
    argv = argv if argv is not None else sys.argv[1:]
    get = lambda flag, default: argv[argv.index(flag) + 1] if flag in argv else default
    bad = 1 if "--strict" in argv else 0
    new_dir = get("--new", "docs")
    core, rv = load(new_dir, "core.json"), load(new_dir, "race_vehicle.json")
    if not (core and rv and rv.get("b")):
        print("No 3-lap data found, nothing to post.")
        return 0
    embed = build(core, rv, os.environ.get("SITE_URL", ""))
    if "--dry-run" in argv:
        print(json.dumps(embed, indent=2, ensure_ascii=False))
        return 0
    if os.environ.get("LAPS_ENABLED", "true").strip().lower() in ("0", "false", "no", "off"):
        print("The 3 laps board is switched off (LAPS_ENABLED=false).")
        return bad
    token = os.environ.get("DISCORD_TOKEN", "")
    channels = channel_ids(os.environ.get("LAPS_CHANNEL_ID") or os.environ.get("RECORDS_CHANNEL_ID"))
    if not token or not channels:
        print("No DISCORD_TOKEN or channel set, so the 3 laps board was not updated.")
        return bad
    return bad if publish_all(token, channels, embed, MARK, "3 laps board") else 0


if __name__ == "__main__":
    sys.exit(main())

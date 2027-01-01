"""Keeps one pinned 'Activity' message up to date in a Discord channel, next to the records message.

Hot boards (most uploads in the last 30 days), most improved (top three climbers) and totals. It works
the same way as the records message: it finds its own message, edits it, and posts and pins a new one
only if it can't find it. The 30 days end at the latest time on the boards, like the site's Start page.

    python -m msabot.activity_board --new docs            # post or edit it
    python -m msabot.activity_board --new docs --dry-run  # just print it
"""
import json
import os
import sys

from .digest import load
from .records_board import publish, add_art, _d
from .site import CAP_CS

MARK = "Route 666 activity board"
DAY = 86400
WINDOW = 30 * DAY
MIN_CS = 1500          # times under 15 s are glitches, like the site


def _anchor(boards):
    a = 0
    for rows in boards["trackBoards"].values():
        for r in rows:
            a = max(a, r[3] or 0)
    return a


def _hot(core, history, cut, anchor, top=5):
    cnt = {}
    for r in history:
        if r[3] >= MIN_CS and cut <= r[5] <= anchor:
            cnt[r[1]] = cnt.get(r[1], 0) + 1
    order = sorted(cnt, key=lambda t: (-cnt[t], t))[:top]
    return [(core["tracks"][t], cnt[t], t + 1) for t in order]


def _improved(core, boards, history, cut, top=3):
    """Places gained on the all-vehicle track boards in the window, added up across tracks.
    Newcomers are not counted. Same rule as the site's Most improved."""
    names = core["names"]
    by_t = {}
    for r in history:
        if r[3] >= MIN_CS:
            by_t.setdefault(r[1], []).append(r)
    gain, jump = {}, {}
    for key, rows in boards["trackBoards"].items():
        t = int(key)
        rows = [r for r in rows if r[2] != CAP_CS]
        if not any(r[3] >= cut for r in rows):
            continue
        pm = {}
        for q in by_t.get(t - 1, []):
            if q[5] < cut and (q[0] not in pm or q[3] < pm[q[0]]):
                pm[q[0]] = q[3]
        prev = []
        for r in rows:
            if r[3] < cut:
                prev.append((r[0], r[2]))
            elif r[0] in pm:
                prev.append((r[0], pm[r[0]]))
        prev.sort(key=lambda x: x[1])
        rank = {n: i + 1 for i, (n, _) in enumerate(prev)}
        for i, r in enumerate(rows):
            if r[3] >= cut and r[0] in rank:
                g = rank[r[0]] - (i + 1)
                if g > 0:
                    gain[r[0]] = gain.get(r[0], 0) + g
                    if r[0] not in jump or g > jump[r[0]][1]:
                        jump[r[0]] = (t, g)
    order = sorted(gain, key=lambda n: (-gain[n], names[n].lower()))[:top]
    return [(names[n], gain[n], core["tracks"][jump[n][0] - 1], jump[n][1]) for n in order]


def _totals(core, boards, history, cut, anchor):
    drivers = set()
    for rows in boards["trackBoards"].values():
        drivers.update(r[0] for r in rows if r[2] != CAP_CS)
    times = sum(1 for rows in boards["classBoards"].values() for r in rows if r[1] != CAP_CS)
    first = {}
    for r in history:
        if r[3] >= MIN_CS and (r[0] not in first or r[5] < first[r[0]]):
            first[r[0]] = r[5]
    new = sum(1 for ep in first.values() if cut <= ep <= anchor)
    return len(drivers), times, new


def _overall(core, boards, history, cut):
    """Moves on the overall board (drivers with a time on all 35 tracks, ranked by total). Compares the
    board now with how it stood at the start of the window, rebuilt from the upload history."""
    names, ntr = core["names"], len(core["tracks"])
    now_best, prev_best = {}, {}
    by = {}
    for r in history:
        if r[3] >= MIN_CS and r[5] < cut:
            k = (r[0], r[1] + 1)
            if k not in by or r[3] < by[k]:
                by[k] = r[3]
    for key, rows in boards["trackBoards"].items():
        t = int(key)
        for r in rows:
            now_best.setdefault(r[0], {})[t] = r[2]
            if r[3] < cut:
                prev_best.setdefault(r[0], {})[t] = r[2]
            elif (r[0], t) in by:
                prev_best.setdefault(r[0], {})[t] = by[(r[0], t)]
    def ranking(best):
        full = sorted((sum(v.values()), n) for n, v in best.items() if len(v) == ntr)
        return {n: i + 1 for i, (_, n) in enumerate(full)}, len(full)
    now, total = ranking(now_best)
    prev, _ = ranking(prev_best)
    up = sorted(((prev[n] - now[n], n) for n in now if n in prev and now[n] < prev[n]), key=lambda x: (-x[0], now[x[1]]))
    joined = sorted((now[n], n) for n in now if n not in prev)
    return [(names[n], prev[n], now[n]) for _, n in up], [(names[n], r) for r, n in joined], total


def build(core, boards, history, site_url=""):
    anchor = _anchor(boards)
    cut = anchor - WINDOW
    hot = _hot(core, history, cut, anchor)
    imp = _improved(core, boards, history, cut)
    moves, joined, ototal = _overall(core, boards, history, cut)
    drivers, times, new = _totals(core, boards, history, cut, anchor)
    fields = []
    if hot:
        lines = ["**%s** · %d uploads %s" % (t, n, "🔥" if i == 0 else "") for i, (t, n, _) in enumerate(hot)]
        fields.append({"name": "Hot boards", "value": "\n".join(l.strip() for l in lines)
                       + "\nThe tracks with the most uploads in the last 30 days.", "inline": False})
    if imp:
        medal = ["🥇", "🥈", "🥉"]
        lines = ["%s **%s** · up %d places in total (biggest jump: %s, +%d)" % (medal[i], n, g, t, j)
                 for i, (n, g, t, j) in enumerate(imp)]
        fields.append({"name": "Most improved this month", "value": "\n".join(lines)
                       + "\nPlaces gained on the all-vehicle track boards, added up across tracks. Newcomers are not counted.",
                       "inline": False})
    if moves or joined:
        lines = ["**%s** · #%d to #%d (up %d)" % (n, a, b, a - b) for n, a, b in moves[:8]]
        if len(moves) > 8:
            lines.append("and %d more" % (len(moves) - 8))
        lines += ["**%s** · new on the overall board at #%d" % (n, r) for n, r in joined[:3]]
        fields.append({"name": "Moved up the overall board", "value": "\n".join(lines)
                       + "\nThe overall board ranks the %d drivers with a time on all 35 tracks by total time." % ototal,
                       "inline": False})
    else:
        fields.append({"name": "Moved up the overall board", "value": "Nobody moved up this month. The overall board ranks the %d drivers with a time on all 35 tracks." % ototal, "inline": False})
    fields.append({"name": "Totals", "value": "**%s** drivers on the boards\n**%s** times on the class boards\n**%s** new drivers this month"
                   % (format(drivers, ","), format(times, ","), format(new, ",")), "inline": False})
    e = {"title": "Route 666 activity", "color": 0xE8651A,
         "description": "The 30 days up to %s, the latest time on the boards." % (_d(anchor) if anchor else "today"),
         "fields": fields,
         "footer": {"text": "%s · data collected %s" % (MARK, (core.get("meta") or {}).get("collected", "?"))}}
    if site_url:
        e["url"] = site_url
    add_art(e, site_url, hot[0][2] if hot else None)      # a photo of the hottest track
    return e


def main(argv=None):
    argv = argv if argv is not None else sys.argv[1:]
    get = lambda flag, default: argv[argv.index(flag) + 1] if flag in argv else default
    strict = "--strict" in argv
    bad = 1 if strict else 0
    new_dir = get("--new", "docs")
    core, boards = load(new_dir, "core.json"), load(new_dir, "boards.json")
    history = load(new_dir, "history.json") or []
    if not (core and boards):
        print("No data found, nothing to post.")
        return 0
    embed = build(core, boards, history, os.environ.get("SITE_URL", ""))
    if "--dry-run" in argv:
        print(json.dumps(embed, indent=2, ensure_ascii=False))
        return 0
    if os.environ.get("ACTIVITY_ENABLED", "true").strip().lower() in ("0", "false", "no", "off"):
        print("The activity board is switched off (ACTIVITY_ENABLED=false).")
        return bad
    token = os.environ.get("DISCORD_TOKEN", "")
    channel = (os.environ.get("ACTIVITY_CHANNEL_ID") or os.environ.get("RECORDS_CHANNEL_ID") or "").strip()
    if not token or not channel:
        print("No DISCORD_TOKEN or channel set, so the activity board was not updated.")
        return bad
    from .discord_api import DiscordAPI
    try:
        print("Activity board %s in channel %s." % (publish(DiscordAPI(token, channel), embed, MARK), channel))
    except Exception as e:
        print("::warning::Could not update the activity board in channel %s: %s" % (channel, e))
        return bad
    return 0


if __name__ == "__main__":
    sys.exit(main())

"""Keeps one pinned 'Records' message up to date in a Discord channel.

It finds its own message (pinned in the channel, else among the recent messages), edits it, and posts
and pins a new one only if it can't find it. It needs no state of its own. It runs after each
leaderboard data update, reads the data files and the upload history, and only ever edits that one
message. A failure here never stops the data update: the workflow step is allowed to fail.

    python -m msabot.records_board --new docs            # post or edit it
    python -m msabot.records_board --new docs --dry-run  # just print it
"""
import datetime
import json
import os
import random
import sys

from .digest import load, _short
from .parse import fmt_cs
from .site import CAP_CS

MARK = "Route 666 records board"
WEEK = 7 * 86400
DAY = 86400


def _d(ep):
    return datetime.datetime.fromtimestamp(ep, datetime.timezone.utc).strftime("%-d %b %Y")


def _gap(cs):
    return "%.2f s" % (cs / 100.0)


def _age(days):
    if days < 60:
        return "%d days" % days
    y, m = divmod(days // 30, 12)
    return ("%d year%s " % (y, "" if y == 1 else "s") if y else "") + ("%d month%s" % (m, "" if m == 1 else "s") if m or not y else "")


def add_art(embed, site_url, track=None):
    """A wide picture for an embed, served from the site itself (GitHub Pages): docs/dc/<track>.jpg is the track
    photo at its own size next to the logo, 1040 px wide (340 tall, content kept in the middle so phones can crop the sides) so Discord keeps the message at full width (a narrow
    image would shrink the whole message to its width). With no track there is just the logo as a small picture.
    Skipped when there is no site address."""
    if not site_url:
        return embed
    base = site_url.rstrip("/")
    if track and 1 <= int(track) <= 35:
        embed["image"] = {"url": "%s/dc/%d.jpg?v=4" % (base, int(track))}
    else:
        embed["thumbnail"] = {"url": base + "/brand.png"}
    return embed


def _records(core, boards):
    """(tracks, classes): track records (any vehicle) and class records, each with the second place.
    tracks: [(t, name, cs, vehicle, ep, second_cs)]   classes: [(t, v, name, cs, ep, second_cs, size)]"""
    names, vehicles = core["names"], core["vehicles"]
    tracks, classes = [], []
    for t, rows in boards["trackBoards"].items():
        rows = [r for r in rows if r[2] != CAP_CS]
        if rows and rows[0][3]:
            tracks.append((int(t), names[rows[0][0]], rows[0][2], vehicles[rows[0][1]], rows[0][3],
                           rows[1][2] if len(rows) > 1 else None))
    for k, rows in boards["classBoards"].items():
        rows = [r for r in rows if r[1] != CAP_CS]
        if len(rows) >= 3 and rows[0][2]:
            t, v = k.split("_")
            classes.append((int(t), int(v), names[rows[0][0]], rows[0][1], rows[0][2],
                            rows[1][1], len(rows)))
    return sorted(tracks), classes


def _before(history, names, t, v, cs, ep):
    """The best earlier time on that board that the new record beat: (name, cs) or None.
    history rows: [nameIdx, track (0-based), vehicle (0-based), cs, change, date]; v=None means any vehicle."""
    best = None
    for r in history:
        if r[1] != t - 1 or (v is not None and r[2] != v - 1) or r[5] >= ep or r[3] <= cs or r[3] < 1500:
            continue
        if best is None or r[3] < best[1]:
            best = (names[r[0]], r[3])
    return best


def build(core, boards, history, site_url="", now=None):
    names, T, V = core["names"], core["tracks"], core["vehicles"]
    tracks, classes = _records(core, boards)
    # the date of the newest time on any board, not just the newest record, so 'this week' means the data's week
    anchor = max([r[3] for rows in boards["trackBoards"].values() for r in rows]
                 + [r[2] for rows in boards["classBoards"].values() for r in rows] + [0])
    fields = []
    pic = None

    # 1. record of the week: the newest overall track record, else a random one to chase
    fresh = [x for x in tracks if x[4] >= anchor - WEEK]
    if fresh:
        t, who, cs, veh, ep, second = max(fresh, key=lambda x: x[4])
        pic = t
        prev = _before(history, names, t, None, cs, ep)
        days = max(0, (anchor - ep) // DAY)
        lines = ["**%s** in the %s: **%s** by **%s**" % (T[t - 1], veh, fmt_cs(cs), _short(who)),
                 (("Improved their own %s by %s." if prev[0].lower() == who.lower() else "Beat %s's %s by %s.") % (
                     (fmt_cs(prev[1]), _gap(prev[1] - cs)) if prev[0].lower() == who.lower() else (_short(prev[0]), fmt_cs(prev[1]), _gap(prev[1] - cs)))) if prev else "A new overall track record.",
                 "Set %s." % _d(ep)]
        fields.append({"name": "Record of the week", "value": "\n".join(lines), "inline": False})
    elif tracks:
        rnd = random.Random("%s:%d" % (MARK, anchor // DAY))
        t, who, cs, veh, ep, second = rnd.choice(tracks)
        pic = t
        days = max(0, (anchor - ep) // DAY)
        lines = ["Nothing new this week, so here is one to chase.",
                 "**%s** in the %s: **%s** by **%s**" % (T[t - 1], veh, fmt_cs(cs), _short(who)),
                 "Set %s, standing for %s.%s" % (_d(ep), _age(days),
                                               (" Second place is %s behind." % _gap(second - cs)) if second else "")]
        fields.append({"name": "A record to chase", "value": "\n".join(lines), "inline": False})

    # 2. newest class records, with the margin they beat the old record by
    newest = sorted(classes, key=lambda x: -x[4])[:5]
    lines = []
    for t, v, who, cs, ep, second, size in newest:
        prev = _before(history, names, t, v, cs, ep)
        if not prev:
            how = "first time set"
        elif prev[0].lower() == who.lower():
            how = "improved their own %s by %s" % (fmt_cs(prev[1]), _gap(prev[1] - cs))
        else:
            how = "beat %s's %s by %s" % (_short(prev[0]), fmt_cs(prev[1]), _gap(prev[1] - cs))
        lines.append("**%s** · %s: **%s** by %s, %s (%s)" % (T[t - 1], V[v - 1], fmt_cs(cs), _short(who), how, _d(ep)))
    if lines:
        fields.append({"name": "Newest class records", "value": "\n".join(lines), "inline": False})

    # 3. oldest records standing, on boards with at least 10 drivers so they are live boards
    live = sorted([x for x in classes if x[6] >= 10], key=lambda x: x[4])[:3]
    lines = []
    for t, v, who, cs, ep, second, size in live:
        days = max(0, (anchor - ep) // DAY)
        lines.append("**%s** · %s: **%s** by %s, unbeaten for **%s** (since %s). Second place is %s behind." % (
            T[t - 1], V[v - 1], fmt_cs(cs), _short(who), _age(days), _d(ep), _gap(second - cs)))
    if lines:
        fields.append({"name": "Oldest records standing", "value": "\n".join(lines), "inline": False})

    collected = core.get("meta", {}).get("collected", "")
    embed = {
        "title": "Route 666 records",
        "color": 0xE8651A,
        "description": "Refreshed every time the leaderboard data updates. A class record is the fastest time in one vehicle on one track.",
        "fields": fields,
        "footer": {"text": "%s · data collected %s" % (MARK, collected) if collected else MARK},
    }
    if site_url:
        embed["url"] = site_url
    add_art(embed, site_url, pic)
    for f in embed["fields"]:
        f["value"] = f["value"][:1020]
    return embed


def find_message(api, bot_id, mark=MARK):
    """Our own records message: pinned in the channel first, else among the recent messages."""
    def ours(m):
        return m.get("author", {}).get("id") == bot_id and any(
            (e.get("footer") or {}).get("text", "").startswith(mark) for e in m.get("embeds", []))
    try:
        for m in api.pins():
            if ours(m):
                return m
    except Exception:
        pass
    for m in api.messages(50):
        if ours(m):
            return m
    return None


def publish(api, embed, mark=MARK):
    """Edit the existing message, or post a new one and pin it. Returns a short description."""
    found = find_message(api, api.me()["id"], mark)
    if found:
        api.edit_embed(found["id"], embed)
        return "edited"
    sent = api.send_embed(embed)
    try:
        api.pin(sent["id"])
        return "posted and pinned"
    except Exception as e:
        return "posted, but could not pin it (%s); it gives the bot a way to find it again" % e


def channel_ids(value):
    """'111, 222' or '111 222' -> ['111', '222'] (no duplicates, order kept)."""
    out = []
    for c in str(value or "").replace(",", " ").replace(";", " ").split():
        if c.isdigit() and c not in out:
            out.append(c)
    return out


def publish_all(token, channels, embed, mark, label):
    """Post or edit the message in every channel. One channel failing never stops the others.
    Returns how many failed."""
    from .discord_api import DiscordAPI
    failed = 0
    for channel in channels:
        try:
            print("%s %s in channel %s." % (label, publish(DiscordAPI(token, channel), embed, mark), channel))
        except Exception as e:
            failed += 1
            print("::warning::Could not update the %s in channel %s: %s" % (label.lower(), channel, e))
    return failed


def main(argv=None):
    argv = argv if argv is not None else sys.argv[1:]
    get = lambda flag, default: argv[argv.index(flag) + 1] if flag in argv else default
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
    if os.environ.get("RECORDS_ENABLED", "true").strip().lower() in ("0", "false", "no", "off"):
        print("The records board is switched off (RECORDS_ENABLED=false).")
        return 1 if "--strict" in argv else 0
    token, channels = os.environ.get("DISCORD_TOKEN", ""), channel_ids(os.environ.get("RECORDS_CHANNEL_ID", ""))
    if not token or not channels:
        print("No DISCORD_TOKEN or RECORDS_CHANNEL_ID set, so the records board was not updated.")
        return 1 if "--strict" in argv else 0
    failed = publish_all(token, channels, embed, MARK, "Records board")
    return 1 if failed and "--strict" in argv else 0


if __name__ == "__main__":
    sys.exit(main())

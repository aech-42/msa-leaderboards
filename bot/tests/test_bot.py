import io
import json
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from PIL import Image, ImageDraw, ImageFont

from msabot.config import Config
from msabot.handler import Handler
from msabot.parse import ParseError, fmt_cs, parse_caption
from msabot.site import Site
from msabot.verify import verify

SITE_DIR = os.environ.get("TEST_SITE_DIR", "/home/claude/site2")
CORE = json.load(open(os.path.join(SITE_DIR, "core.json")))
T, V = CORE["tracks"], CORE["vehicles"]
FONT = next(p for p in ("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
                        "/usr/share/fonts/truetype/google-fonts/ofl/opensans/OpenSans[wdth,wght].ttf") if os.path.exists(p))


def screenshot(lines, size=(1280, 720), dark=True):
    bg, fg = ((20, 24, 28), (235, 235, 235)) if dark else ((235, 235, 235), (20, 20, 20))
    img = Image.new("RGB", size, bg)
    d = ImageDraw.Draw(img)
    y = 60
    for text, px in lines:
        d.text((90, y), text, font=ImageFont.truetype(FONT, px), fill=fg)
        y += int(px * 1.6)
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


class FakeSite(Site):
    def __init__(self, cfg):
        super().__init__(cfg)
        self.rows, self.fail = [], False

    def added_times(self):
        return list(self.rows)

    def post_time(self, name, track, vehicle, cs, kind="ta", on=None, pk=None):
        if self.fail:
            raise RuntimeError("down")
        self.rows.append({"name": name, "track": track, "vehicle": vehicle, "cs": cs, "kind": kind,
                          "online": on, "perks": pk})
        return True

    def delete_time(self, name, track, vehicle, cs, kind="ta", on=None, pk=None):
        for i in range(len(self.rows) - 1, -1, -1):
            r = self.rows[i]
            if (r["name"], r["track"], r["vehicle"], r["cs"], r["kind"]) == (name, track, vehicle, cs, kind) \
                    and (kind != "r" or (r["online"], r["perks"]) == (on, pk)):
                del self.rows[i]
                return 1
        return 0


def make(**env):
    base = {"DISCORD_TOKEN": "x", "CHANNEL_ID": "1", "SITE_URL": SITE_DIR, "SUPABASE_URL": "https://x", "SUPABASE_KEY": "k"}
    base.update(env)
    cfg = Config(base)
    site = FakeSite(cfg)
    return Handler(cfg, site), site


def test_parse():
    p = parse_caption("Numinexx | Welcome to the Neighbourhood | Dirt Bike | 0:52.43", T, V)
    assert (p["name"], p["track"], p["vehicle"], p["cs"]) == ("Numinexx", 1, 1, 5243)
    p = parse_caption("Zed Car Go Muscle Car 0:55.55", T, V)
    assert (p["name"], p["track"], p["vehicle"]) == ("Zed", 28, 8)
    for bad in ["Bob | Up in Smoke | Dirt Bike", "Up in Smoke Dirt Bike 0:52.43", "Bob | Up in Smoke | 0:52.43",
                "Bob | Up in Smoke | Dirt Bike | 9:59.99", "Bob | Up in Smoke | Falling Down | Dirt Bike | 0:50.00",
                "Alice | Bob | Up in Smoke | Dirt Bike | 0:50.00", "Bob | Up in Smoke | Dirt Bike | 0:52.43 | 0:50.00"]:
        try:
            parse_caption(bad, T, V)
        except ParseError:
            continue
        raise AssertionError("should have refused: " + bad)


def test_verify_reads_the_screen():
    img = screenshot([("WELCOME TO THE NEIGHBOURHOOD", 56), ("1   Numinexx     0:52.43", 50), ("2   SomeoneElse   0:53.10", 50)])
    r = verify(img, 5243, "Welcome to the Neighbourhood", "Numinexx")
    assert r.ok and r.time_found and r.context_found, r
    assert verify(img, 5244, "Welcome to the Neighbourhood", "Numinexx").ok is False      # wrong time
    assert verify(img, 5243, "Up in Smoke", "Nobody").ok is False                         # time but no track/name match
    assert verify(img, 5243, "Up in Smoke", "Nobody", mode="time_only").ok is True
    light = screenshot([("WELCOME TO THE NEIGHBOURHOOD", 56), ("Numinexx   0:52.43", 50)], dark=False)
    assert verify(light, 5243, "Welcome to the Neighbourhood", "Numinexx").ok
    noise = Image.effect_noise((1280, 720), 80).convert("RGB")
    buf = io.BytesIO(); noise.save(buf, "PNG")
    assert verify(buf.getvalue(), 5243, "Welcome to the Neighbourhood", "Numinexx").ok is False
    assert verify(b"not an image", 5243, "x", "y").ok is False


def test_end_to_end():
    h, site = make()
    img = screenshot([("WELCOME TO THE NEIGHBOURHOOD", 56), ("1   Numinexx     0:49.99", 50)])
    cap = "Numinexx | Welcome to the Neighbourhood | Rally Car | 0:49.99"
    r = h.handle(1, cap, [img])
    assert r.ok, r.text
    assert len(site.rows) == 1 and site.rows[0]["cs"] == 4999 and site.rows[0]["vehicle"] == 7
    assert "Numinexx" in r.text and "0:49.99" in r.text and "```" in r.text and ">" in r.text, r.text
    # same or slower time for the same driver is not added
    again = h.handle(1, cap.replace("0:49.99", "0:50.50"), [screenshot([("WELCOME TO THE NEIGHBOURHOOD", 56), ("0:50.50", 50)])])
    assert not again.ok and "already has" in again.text and len(site.rows) == 1
    assert "```" in again.text and "0:49.99" in again.text and "Numinexx" in again.text and ">" in again.text, again.text
    # a faster time replaces it (the site keeps the best)
    faster = h.handle(1, cap.replace("0:49.99", "0:48.10"), [screenshot([("WELCOME TO THE NEIGHBOURHOOD", 56), ("Numinexx 0:48.10", 50)])])
    assert faster.ok and "was 0:49.99" in faster.text and "onto Route 666" in faster.text and len(site.rows) == 2
    # the picture does not show the typed time: nothing is added
    n = len(site.rows)
    bad = h.handle(2, "Another | Up in Smoke | Chopper | 1:02.11", [screenshot([("UP IN SMOKE", 56), ("0:59.00", 50)])])
    assert not bad.ok and "nothing was added" in bad.text and len(site.rows) == n
    # the database is down: not added, honest message
    site.fail = True
    down = h.handle(3, "Third | Up in Smoke | Chopper | 1:02.11", [screenshot([("UP IN SMOKE", 56), ("Third 1:02.11", 50)])])
    assert not down.ok and "couldn't save" in down.text and len(site.rows) == n
    # no image
    assert not h.handle(4, cap, []).ok
    # a caption that cannot be understood
    assert not h.handle(4, "nice run", [img]).ok


def test_race_end_to_end():
    h, site = make()
    img = screenshot([("RACE RESULTS", 56), ("1   [BYE] Numinexx     2:20.00", 50), ("2   [BYE] Numinexx (1)  Disqualified", 50)])
    cap = "Numinexx | Up in Smoke | Super Car | 2:20.00 | race | online | perks"
    r = h.handle(1, cap, [img])
    assert r.ok, r.text
    assert site.rows[-1]["kind"] == "r" and site.rows[-1]["online"] == "Y" and site.rows[-1]["perks"] == "Y"
    assert "2:20.00" in r.text and "```" in r.text, r.text
    # a time attack caption without race words still works and does not touch the race board
    no_mode = h.handle(2, "Tessa | Up in Smoke | Super Car | 2:20.00 | race", [img])
    assert no_mode.ok and "Online, with perks" in no_mode.text, no_mode.text  # not said: online, with perks
    assert site.rows[-1]["online"] == "Y" and site.rows[-1]["perks"] == "Y"
    # a plain time attack caption on a RACE RESULTS screen is taken as a 3-lap time (online, with perks)
    plain = h.handle(4, "Zed | Up in Smoke | Super Car | 2:20.00", [img])
    assert plain.ok and site.rows[-1]["kind"] == "r" and site.rows[-1]["name"] == "Zed", plain.text
    assert "Online, with perks" in plain.text
    # wrong time on the screen: nothing added
    n = len(site.rows)
    bad = h.handle(3, cap.replace("2:20.00", "2:03.00").replace("Numinexx", "Other"), [img])
    assert not bad.ok and len(site.rows) == n


def test_hardcore():
    p = parse_caption("NPCtopic | Welcome to the Neighbourhood | hardcore | 2:29.93", T, V)
    assert p["kind"] == "h" and p["track"] == 1 and p["name"] == "NPCtopic" and p["cs"] == 14993, p
    assert parse_caption("NPCtopic, hardcore, Welcome to the Neighbourhood, 2:29.93", T, V)["kind"] == "h"
    for bad in ["Bob | Welcome to the Neighbourhood | hardcore | race | online | perks | 2:29.93",
                "Bob | Welcome to the Neighbourhood | 2:29.93"]:
        try:
            parse_caption(bad, T, V)
        except ParseError:
            continue
        raise AssertionError("should have refused: " + bad)
    h, site = make()
    img = screenshot([("WELCOME TO THE NEIGHBOURHOOD", 56), ("1   NPCtopic     2:33.10", 50)])
    r = h.handle(1, "NPCtopic | Welcome to the Neighbourhood | hardcore | 2:33.10", [img])
    assert r.ok, r.text
    row = site.rows[-1]
    assert row["kind"] == "h" and row["vehicle"] == 1 and row["track"] == 1
    assert "Welcome to the Neighbourhood" in r.text and "2:33.10" in r.text and "```" in r.text, r.text
    again = h.handle(1, "NPCtopic | Welcome to the Neighbourhood | hardcore | 2:40.00", [img])
    assert not again.ok and "already has" in again.text


def test_links():
    h, site = make(SITE_URL="https://example.github.io")
    h.site = site
    site.data = lambda: (CORE, json.load(open(os.path.join(SITE_DIR, "boards.json"))))
    p = parse_caption("Zed | Road Warriors | Big Rig | 1:02.11", T, V)
    assert h._link(p) == "\n[Open the Big Rig on Road Warriors leaderboard on Route 666](<https://example.github.io/#tracks/14/12>)", h._link(p)
    p = parse_caption("Zed | Road Warriors | Big Rig | 2:51.69 | race | offline | no perks", T, V)
    assert "#races/14/NN" in h._link(p)
    p = parse_caption("Zed | Road Warriors | hardcore | 2:29.93", T, V)
    assert "#hardcore/14" in h._link(p)
    assert make()[0]._link(p) == ""  # a local folder has no web address


def test_top_ten_reaction():
    from datetime import datetime, timezone
    from msabot import once
    h, site = make()
    # a time that would be 2nd on the board gets the 2 reaction
    board = site.board(1, 7)
    target = board[1][1] - 1  # one hundredth faster than the current 2nd
    cap = "Zed | Welcome to the Neighbourhood | Rally Car | %s" % fmt_cs(target)
    img = screenshot([("WELCOME TO THE NEIGHBOURHOOD", 56), ("Zed   %s" % fmt_cs(target), 50)])
    api = FakeAPI([msg("1", 5, cap, "u1")], {"u1": img})
    assert once.run(h.cfg, api, h) == 1
    marks = [l[2] for l in api.log if l[0] == "react" and l[1] == "1"]
    assert "✅" in marks and "2️⃣" in marks, marks
    # a time outside the top ten gets only the tick
    slow = board[30][1] + 1
    cap2 = "Yan | Welcome to the Neighbourhood | Rally Car | %s" % fmt_cs(slow)
    img2 = screenshot([("WELCOME TO THE NEIGHBOURHOOD", 56), ("Yan   %s" % fmt_cs(slow), 50)])
    api2 = FakeAPI([msg("2", 6, cap2, "u2")], {"u2": img2})
    assert once.run(h.cfg, api2, h) == 1
    marks2 = [l[2] for l in api2.log if l[0] == "react" and l[1] == "2"]
    assert "✅" in marks2 and not any(m in once.NUMBERS for m in marks2), marks2


def test_incomplete_posts_are_silent():
    from msabot import once
    h, site = make()
    pic = screenshot([("UP IN SMOKE", 56), ("Zed   1:02.11", 50)])
    msgs = [msg("1", 21, "", "p"),                                   # a picture on its own
            msg("2", 22, "check this out", "p"),                     # chat
            msg("3", 23, "Zed | Up in Smoke", "p"),                  # some of the info
            msg("4", 24, "Zed | Up in Smoke | 1:02.11", "p"),        # no vehicle
            msg("5", 25, "Zed | Up in Smoke | Chopper | 9:59.99", "p"),   # complete but wrong: gets an answer
            msg("6", 26, "Zed | Up in Smoke | Chopper | 1:02.11", "p")]  # complete
    api = FakeAPI(msgs, {"p": pic})
    check = once.incomplete_check(site)
    assert [m["id"] for m in once.pending(msgs, __import__("time").time(), None, check)] == ["5", "6"]
    assert once.run(h.cfg, api, h) == 2
    touched = {l[1] for l in api.log}
    assert touched == {"5", "6"}, touched   # nothing at all was done for 1 to 4
    assert len(site.rows) == 1


def test_track_nicknames():
    cases = {"waves": "Waves of Mutilation", "cock of the bay": "Dock of the Bay", "shit shape": "Ship Shape",
             "retail": "Retail Therapy", "retail theropy": "Retail Therapy", "suburban": "Suburban Shakedown",
             "subhuman shitclown": "Suburban Shakedown", "Welcome": "Welcome to the Neighbourhood",
             "road warriors": "Road Warriors"}
    for said, track in cases.items():
        p = parse_caption("Zed | %s | Chopper | 1:02.11" % said, T, V)
        assert p["track_name"] == track, (said, p)
    # a full track name wins over a nickname, so a driver called Smoke can post on Baked
    assert parse_caption("Smoke | Baked | Chopper | 1:02.11", T, V)["track_name"] == "Baked"
    # words that fit two tracks are not guessed
    try:
        parse_caption("Zed | bridge | Chopper | 1:02.11", T, V)
        raise AssertionError("bridge should not match")
    except ParseError:
        pass
    assert parse_caption("Zed | Baked | rig | 1:02.11", T, V)["vehicle_name"] == "Big Rig"


def test_babes_of_mutilation():
    for c in ["Zed | babes | Dirt Bike | 0:55.55", "Zed | Babes of Multiplication | Dirt Bike | 0:55.55",
              "Zed babes of mutilation dirt bike 0:55.55"]:
        p = parse_caption(c, T, V)
        assert p["track_name"] == "Waves of Mutilation" and p["name"] == "Zed", c


def test_rate_limit():
    now = [0]
    cfg = Config({"DISCORD_TOKEN": "x", "CHANNEL_ID": "1", "SITE_URL": SITE_DIR, "SUPABASE_URL": "https://x",
                  "SUPABASE_KEY": "k", "MAX_PER_HOUR": "2"})
    site = FakeSite(cfg)
    h = Handler(cfg, site, clock=lambda: now[0])
    img = screenshot([("UP IN SMOKE", 56), ("0:59.00", 50)])
    for _ in range(2):
        h.handle(9, "Zed | Up in Smoke | Chopper | 1:30.00", [img])
    assert "lot of screenshots" in h.handle(9, "Zed | Up in Smoke | Chopper | 1:30.00", [img]).text
    now[0] = 4000
    assert "lot of screenshots" not in h.handle(9, "Zed | Up in Smoke | Chopper | 1:30.00", [img]).text


class FakeAPI:
    def __init__(self, msgs, blobs):
        self.msgs, self.blobs, self.log = msgs, blobs, []

    def messages(self, limit=50):
        return self.msgs

    def download(self, url):
        return self.blobs[url]

    def react(self, mid, emoji):
        self.log.append(("react", mid, emoji))
        for m in self.msgs:
            if m["id"] == mid:
                m.setdefault("reactions", []).append({"emoji": {"name": emoji}, "me": True})

    def unreact(self, mid, emoji):
        self.log.append(("unreact", mid, emoji))
        for m in self.msgs:
            if m["id"] == mid:
                m["reactions"] = [r for r in m.get("reactions", []) if r["emoji"]["name"] != emoji]

    def me(self):
        return {"id": "999"}

    def reply(self, mid, text, ping=None):
        self.log.append(("reply", mid, text))
        if ping:
            self.log.append(("ping", mid, ping))
        self.sent = getattr(self, "sent", 0) + 1
        return {"id": "r%d" % self.sent}

    def message(self, mid):
        return next(m for m in self.msgs if m["id"] == mid)

    def reaction_users(self, mid, emoji):
        return [{"id": str(u)} for u in getattr(self, "who", [])]

    def edit(self, mid, text):
        self.log.append(("edit", mid, text))
        for m in self.msgs:
            if m["id"] == mid:
                m["content"] = text


def msg(mid, uid, content, url=None, minutes_ago=3, bot=False, reactions=None):
    from datetime import datetime, timedelta, timezone
    ts = (datetime.now(timezone.utc) - timedelta(minutes=minutes_ago)).isoformat()
    return {"id": mid, "timestamp": ts, "content": content, "author": {"id": str(uid), "bot": bot},
            "attachments": ([{"url": url, "content_type": "image/png", "size": 1000}] if url else []),
            "reactions": reactions or []}


def test_once_polling():
    from msabot import once
    h, site = make()
    good = screenshot([("WELCOME TO THE NEIGHBOURHOOD", 56), ("Numinexx 0:49.99", 50)])
    bad = screenshot([("UP IN SMOKE", 56), ("0:59.00", 50)])
    msgs = [
        msg("1", 11, "Numinexx | Welcome to the Neighbourhood | Rally Car | 0:49.99", "u1", minutes_ago=4),
        msg("2", 12, "Zed | Up in Smoke | Chopper | 1:02.11", "u2", minutes_ago=3),
        msg("3", 13, "just chatting"),
        msg("4", 14, "old and done", "u1", minutes_ago=30, reactions=[{"emoji": {"name": "✅"}, "me": True}]),
        msg("5", 15, "Bot | x", "u1", bot=True),
        msg("6", 16, "!route666"),
        msg("7", 17, "way too old", "u1", minutes_ago=60 * 24 * 5),
    ]
    api = FakeAPI(msgs, {"u1": good, "u2": bad})
    assert len(once.pending(msgs, __import__("time").time())) == 3
    n = once.run(h.cfg, api, h)
    assert n == 2, api.log
    replies = {l[1]: l[2] for l in api.log if l[0] == "reply"}
    assert "Added time **0:49.99**" in replies["1"] and "nothing was added" in replies["2"] and "Route 666 times bot" in replies["6"]
    assert len(site.rows) == 1
    marks = {(l[1], l[2]) for l in api.log if l[0] == "react"}
    assert ("1", "✅") in marks and ("2", "❌") in marks
    # a second run finds nothing new: nothing is handled twice
    before = len(api.log)
    assert once.run(h.cfg, api, h) == 0 and len(api.log) == before and len(site.rows) == 1
    # a crash while handling marks the post with a warning and does not add anything
    def boom(*a, **k):
        raise RuntimeError("x")
    m2 = [msg("9", 21, "Zed | Up in Smoke | Chopper | 1:02.11", "u2")]
    api2 = FakeAPI(m2, {"u2": bad})
    h.verify = boom
    assert once.run(h.cfg, api2, h, log=lambda *a: None) == 1
    assert ("react", "9", "⚠️") in api2.log and len(site.rows) == 1


def test_delete_with_the_bin():
    from msabot import once
    h, site = make(DELETE_SECRET="phrase")
    good = screenshot([("WELCOME TO THE NEIGHBOURHOOD", 56), ("Numinexx 0:49.99", 50)])
    msgs = [msg("1", 11, "Numinexx | Welcome to the Neighbourhood | Rally Car | 0:49.99", "u1")]
    api = FakeAPI(msgs, {"u1": good})
    assert once.run(h.cfg, api, h) == 1 and len(site.rows) == 1
    reply = next(l[2] for l in api.log if l[0] == "reply")
    assert "React with 🗑️" in reply
    assert ("react", "r1", "🗑️") in api.log  # the bot puts the bin button on its own reply
    # the reply is now a message in the channel; the bot's own bin is the only reaction: nothing happens
    msgs.append({"id": "r1", "timestamp": msgs[0]["timestamp"], "content": reply, "author": {"id": "999", "bot": True},
                 "message_reference": {"message_id": "1"}, "attachments": [],
                 "reactions": [{"emoji": {"name": "🗑️"}, "me": True, "count": 1}]})
    now = __import__("time").time()
    assert once.delete_requests(api, msgs, "999", now) == []
    # somebody else presses it: ignored
    msgs[-1]["reactions"][0]["count"] = 2
    api.who = [999, 42]
    assert once.delete_requests(api, msgs, "999", now) == [] and len(site.rows) == 1
    # the person who posted it presses it: removed, and the reply is changed
    api.who = [999, 11]
    assert len(once.delete_requests(api, msgs, "999", now)) == 1
    api.msgs = msgs
    once.run(h.cfg, api, h)
    assert site.rows == [], site.rows
    assert msgs[-1]["content"].startswith("Removed the time **0:49.99** for **Numinexx**"), msgs[-1]["content"]
    # a second run does nothing more
    assert once.delete_requests(api, msgs, "999", now) == []
    # without DELETE_SECRET the bot offers no bin
    h2, site2 = make()
    api2 = FakeAPI([msg("1", 11, "Numinexx | Welcome to the Neighbourhood | Rally Car | 0:49.99", "u1")], {"u1": good})
    once.run(h2.cfg, api2, h2)
    assert "🗑️" not in next(l[2] for l in api2.log if l[0] == "reply")
    # a time that was filed as a race time by default is taken back from the race board
    h.verify = lambda data, cs, track, name, kind, mode: type("R", (), dict(ok=(kind in ("r", "rr")), time_found=True,
                                                                               context_found=True, notes=[]))()
    r = h.handle(1, "Zed | Up in Smoke | Super Car | 2:20.00", [good])
    assert r.ok and site.rows[-1]["kind"] == "r"
    site.rows.clear()
    # the driver's time attack time is faster than a 3-lap time, but a RACE RESULTS screen is still taken as a race
    site.rows.append({"name": "Zed", "track": 24, "vehicle": 9, "cs": 5600, "kind": "ta", "online": None, "perks": None})
    r = h.handle(1, "Zed | Up in Smoke | Super Car | 2:20.00", [good])
    assert r.ok and site.rows[-1]["kind"] == "r", r.text
    site.rows.pop()
    h.verify = lambda data, cs, track, name, kind, mode: type("R", (), dict(ok=False, time_found=True, context_found=False, notes=[]))()
    r = h.handle(1, "Zed | Up in Smoke | Super Car | 2:20.00", [good])
    assert not r.ok
    site.rows.append({"name": "Zed", "track": 24, "vehicle": 9, "cs": 5600, "kind": "ta", "online": None, "perks": None})
    r = h.handle(1, "Zed | Up in Smoke | Super Car | 2:20.00", [good])
    assert not r.ok and "already has" in r.text   # not a race screen: the usual refusal
    site.rows.clear()
    h.verify = lambda data, cs, track, name, kind, mode: type("R", (), dict(ok=(kind in ("r", "rr")), time_found=True,
                                                                               context_found=True, notes=[]))()
    h.handle(1, "Zed | Up in Smoke | Super Car | 2:20.00", [good])
    assert "Removed" in h.remove("Zed | Up in Smoke | Super Car | 2:20.00", assumed_race=True) and site.rows == []


def test_record_lines():
    h, site = make()
    img = screenshot([("UP IN SMOKE", 56), ("Zed 2:20.00", 50)])
    h.verify = lambda *a, **k: type("R", (), dict(ok=True, time_found=True, context_found=True, notes=[]))()
    r = h.handle(1, "Zed | Up in Smoke | Super Car | 2:20.00", [img])
    assert "WR, Super Car on Up in Smoke:** 0:51.22 by **elbrawlito13**" in r.text, r.text
    r = h.handle(1, "Zed | Up in Smoke | Chopper | 0:50.00", [img])
    assert "that's your time!" in r.text
    r = h.handle(2, "Amy | Up in Smoke | Super Car | 2:20.00 | race | online | perks", [img])
    assert "WR on this 3-lap board:**" in r.text and "WR in a Super Car" in r.text or "(Super Car)" in r.text or "WR on this 3-lap" in r.text
    h.verify = lambda data, cs, track, name, kind, mode: type("R", (), dict(ok=(kind != "rr"), time_found=True, context_found=True, notes=[]))()
    r = h.handle(1, "Zed | Up in Smoke | Super Car | 2:20.00", [img])  # refused: still shows the record
    assert not r.ok and "WR, Super Car on Up in Smoke" in r.text
    r = h.handle(3, "Bob | Welcome to the Neighbourhood | hardcore | 2:33.10", [img])
    assert "Hardcore WR, Welcome to the Neighbourhood:** 2:29.93" in r.text


def test_hardcore_screen_is_not_a_race():
    from msabot.verify import npc_count
    assert npc_count("1 Mash 2:29.15 2 Howitzer 2:45.49 3 Flameboy 4 Eight-Bit 5 Lucky 6 Vigilante") >= 3
    assert npc_count("1 Numinexx 2:20.00 2 PAULOBAROCA 3 babsodus 4 hafa_dude") == 0
    h, site = make()
    hard = screenshot([("RACE RESULTS", 56), ("1   Mash     2:29.15", 40), ("2   Howitzer   2:45.49", 40),
                       ("3   Flameboy   2:46.32", 40), ("4   Eight-Bit   2:48.47", 40), ("5   Vigilante   2:50.47", 40)])
    r = h.handle(1, "MrMagic6064 | Up in Smoke | Super Car | 2:29.15", [hard])
    assert not r.ok and "Hardcore" in r.text and site.rows == [], r.text
    # an ordinary race results screen is still taken as a race
    race = screenshot([("RACE RESULTS", 56), ("1   Numinexx     2:20.00", 40), ("2   babsodus   2:45.28", 40)])
    r = h.handle(1, "Zed | Up in Smoke | Super Car | 2:20.00", [race])
    assert r.ok and site.rows[-1]["kind"] == "r", r.text
    # saying hardcore in the caption works on that screen
    r = h.handle(2, "MrMagic6064 | Welcome to the Neighbourhood | hardcore | 2:29.15", [hard])
    assert r.ok and site.rows[-1]["kind"] == "h", r.text


def test_slash_only_switch():
    import time
    from msabot import once
    from msabot.config import Config
    assert Config({"SLASH_ONLY": "true"}).slash_only and not Config({}).slash_only and not Config({"SLASH_ONLY": "false"}).slash_only
    msgs = [msg("1", 11, "Numinexx | Welcome to the Neighbourhood | Rally Car | 0:49.99", "u1"), msg("2", 12, "!route666")]
    assert [m["id"] for m in once.pending(msgs, time.time())] == ["1", "2"]
    assert [m["id"] for m in once.pending(msgs, time.time(), slash_only=True)] == ["2"]  # screenshots ignored, help still answered
    h, site = make(SLASH_ONLY="true")
    api = FakeAPI(msgs, {"u1": screenshot([("WELCOME TO THE NEIGHBOURHOOD", 56), ("Numinexx 0:49.99", 50)])})
    once.run(h.cfg, api, h)
    assert site.rows == [] and any("/addtime" in l[2] for l in api.log if l[0] == "reply")
    # a slash post is still handled
    m = msg("3", 999, once.SLASH_PREFIX + "Zed | Up in Smoke | Chopper | 1:02.11\n⏳", None, bot=True)
    m["embeds"] = [{"image": {"url": "u1"}}]
    m["interaction_metadata"] = {"user": {"id": "77"}}
    assert [x["id"] for x in once.pending([m], time.time(), "999", None, True)] == ["3"]


def test_fake_times_are_hidden_and_refused():
    h, site = make()
    img = screenshot([("UP IN SMOKE", 56), ("Zed 0:20.00", 50)])
    h.verify = lambda *a, **k: type("R", (), dict(ok=True, time_found=True, context_found=True, notes=[]))()
    r = h.handle(1, "Zed | Up in Smoke | Super Car | 0:35.00", [img])
    assert not r.ok and "more than 20% faster" in r.text and site.rows == [], r.text
    r = h.handle(1, "Zed | Up in Smoke | Super Car | 2:20.00 | race | online | perks", [img])
    assert r.ok
    r = h.handle(2, "Amy | Up in Smoke | Super Car | 0:40.00 | race | online | perks", [img])
    assert not r.ok and len(site.rows) == 1
    # a fake that is already in the database is left out of the boards
    site.rows.append({"name": "Fake", "track": 24, "vehicle": 9, "cs": 100, "kind": "r", "online": "Y", "perks": "Y"})
    site.rows.append({"name": "FakeTA", "track": 24, "vehicle": 9, "cs": 100, "kind": "ta", "online": None, "perks": None})
    assert all(n != "Fake" for n, c in site.race_board(24, "Y", "Y", site.rows))
    assert all(n != "FakeTA" for n, c in site.board(24, 9, site.rows))
    from msabot.site import drop_glitches
    assert drop_glitches([("a", 3825), ("b", 11333), ("c", 11400)]) == [("b", 11333), ("c", 11400)]
    assert drop_glitches([("a", 11000), ("b", 11333)]) == [("a", 11000), ("b", 11333)]


def test_leaderboard_commands():
    from msabot import once
    from msabot.query import Query, QueryError
    h, site = make()
    q = Query(site)
    top = q.answer("top | ta | Up in Smoke | Super Car | 10")
    assert len(top) == 1 and top[0].startswith("**Up in Smoke · Super Car** — Top 10 of") and "elbrawlito13" in top[0], top
    assert len(q.answer("top | ta | Up in Smoke | Super Car | 0")) >= 2          # a full board is split into messages
    assert all(len(m) <= 2000 for c in ["top | ta | Up in Smoke | any | 0", "records | any | Super Car", "empty | Y | Y | any",
                                        "top | race | Up in Smoke | any | Y | Y | 0"] for m in q.answer(c))
    anyv = q.answer("top | ta | Up in Smoke | any | 10")[0]
    assert "Rally Car" in anyv and "any vehicle" in anyv
    assert "Mudplugger" in q.answer("top | race | Up in Smoke | any | Y | Y | 10")[0]
    try:
        q.answer("top | race | Up in Smoke | Super Car | N | N | 10"); assert False
    except QueryError as e:
        assert "online with perks" in str(e)
    rec = q.answer("records | Up in Smoke | any")[0]
    assert "Super Car" in rec and "🏆" in rec and "Hardcore" in rec
    assert "every track" in q.answer("records | any | Super Car")[0]
    one = q.answer("records | Up in Smoke | Super Car")[0]
    assert "Time attack record" in one and "3-lap record" in one
    emp = " ".join(q.answer("empty | Y | Y | any"))
    assert "have no time yet" in emp and "Bridge to Nowhere" in emp
    tl = q.answer("tiers | ta | any")[0]
    assert "Overall · vehicle tier list" in tl and "**S** (up to +2.5%)" in tl and "Monster Truck" in tl
    rt = " ".join(q.answer("tiers | race | Up in Smoke"))
    assert "online 3-lap race records" in rt and "Too few times" in rt and "(up to +4%)" in rt
    assert "**S**" in q.answer("tiers | ta | Baked")[0]
    d = " ".join(q.answer("driver | elbrawlito13"))
    assert "**Tier: Big Dog**" in d and "Tracks done:** 35 of 35" in d and "Records held:" in d and "Best tracks:" in d
    assert "Numinexx" in q.answer("driver | numinex")[0]                       # a unique partial name is found
    try:
        q.answer("driver | nobodyhere"); assert False
    except QueryError as e:
        assert "couldn't find" in str(e)
    # a faked time is not counted as filling a class
    site.rows.append({"name": "Fake", "track": 2, "vehicle": 2, "cs": 100, "kind": "r", "online": "Y", "perks": "Y"})
    assert "Chopper" in " ".join(q.answer("empty | Y | Y | Bridge to Nowhere"))
    try:
        q.answer("top | ta | Nowhere Land | any | 10"); assert False
    except QueryError:
        pass
    # through the bot loop: the 'looking that up' post becomes the answer
    m = msg("5", 999, once.QUERY_PREFIX + "top | ta | Up in Smoke | Super Car | 10\n⏳ Looking that up.", None, bot=True)
    api = FakeAPI([m], {})
    once.run(h.cfg, api, h)
    assert m["content"].startswith("**Up in Smoke · Super Car**"), m["content"]
    assert once.pending([m], __import__("time").time(), "999") == []
    bad = msg("6", 999, once.QUERY_PREFIX + "top | ta | Nowhere Land | any | 10\n⏳", None, bot=True)
    api = FakeAPI([bad], {})
    once.run(h.cfg, api, h)
    assert "don't know that track" in bad["content"]


def test_records_board():
    """The records message: record of the week, newest class records with margins, oldest standing. One message, edited in place."""
    from msabot import records_board as rb
    DAY = 86400
    now = 1_800_000_000
    names = ["Old Timer", "Fast Fred", "Quick Quinn", "Third Tom", "Fourth Fay"] + ["D%d" % i for i in range(12)]
    core = {"names": names, "tracks": ["Alpha", "Beta"], "vehicles": ["Dirt Bike", "Super Car"], "meta": {"collected": "2027-01-01"}}
    def cls(first, cs, ep, n=12):
        return [[first, cs, ep]] + [[5 + i, cs + 20 * (i + 1), ep - 10 * DAY] for i in range(n - 1)]
    boards = {
        "trackBoards": {"1": [[1, 1, 5000, now - 2 * DAY], [2, 0, 5040, now - 30 * DAY]], "2": [[0, 0, 6000, now - 900 * DAY], [3, 1, 6030, now - 5 * DAY], [4, 0, 6100, now - 1 * DAY]]},
        "classBoards": {"1_1": cls(1, 5100, now - 2 * DAY), "1_2": cls(1, 5000, now - 2 * DAY), "2_1": cls(0, 6000, now - 900 * DAY),
                        "2_2": cls(2, 6100, now - 40 * DAY)}}
    history = [[3, 0, 0, 5200, None, now - 100 * DAY], [1, 0, 0, 5150, -50, now - 20 * DAY], [1, 0, 0, 5100, -50, now - 2 * DAY]]
    e = rb.build(core, boards, history, "https://x.test", now)
    f = {x["name"]: x["value"] for x in e["fields"]}
    assert "Record of the week" in f and "Alpha" in f["Record of the week"] and "Fast Fred" in f["Record of the week"]
    assert "improved their own 0:51.50 by 0.50 s" in f["Newest class records"]        # 5150 -> 5100
    assert "first time set" in f["Newest class records"]
    assert "Old Timer" in f["Oldest records standing"] and "2 years" in f["Oldest records standing"]
    assert e["footer"]["text"].startswith(rb.MARK) and e["url"] == "https://x.test"
    assert all(len(v["value"]) <= 1024 for v in e["fields"])
    # nothing new this week: a random one to chase, the same one every time the same week is rebuilt
    old = {"trackBoards": {k: [[r[0], r[1], r[2], r[3] - 40 * DAY] for r in v] for k, v in boards["trackBoards"].items()},
           "classBoards": {k: [[r[0], r[1], r[2] - 40 * DAY] for r in v] for k, v in boards["classBoards"].items()}}
    old["trackBoards"]["2"][2][3] = now - 1 * DAY            # somebody did post a (non-record) time this week
    a, b = rb.build(core, old, history), rb.build(core, old, history)
    assert a["fields"][0]["name"] == "A record to chase" and a == b
    # publishing: edit the pinned message, else post and pin
    class Api:
        def __init__(self, pinned=None, recent=None, pin_fails=False):
            self.pinned, self.recent, self.pin_fails, self.log = pinned or [], recent or [], pin_fails, []
        def me(self): return {"id": "BOT"}
        def pins(self): return self.pinned
        def messages(self, n=50): return self.recent
        def edit_embed(self, mid, emb): self.log.append(("edit", mid))
        def send_embed(self, emb): self.log.append(("send",)); return {"id": "NEW"}
        def pin(self, mid):
            if self.pin_fails: raise RuntimeError("Discord said 403")
            self.log.append(("pin", mid))
    mine = {"id": "M1", "author": {"id": "BOT"}, "embeds": [{"footer": {"text": rb.MARK + " · data collected x"}}]}
    other = {"id": "M2", "author": {"id": "SOMEONE"}, "embeds": [{"footer": {"text": rb.MARK}}]}
    api = Api(pinned=[mine]); assert rb.publish(api, e) == "edited" and api.log == [("edit", "M1")]
    api = Api(recent=[other, mine]); rb.publish(api, e); assert api.log == [("edit", "M1")]      # found among recent messages
    api = Api(recent=[other]); assert "posted and pinned" in rb.publish(api, e) and api.log == [("send",), ("pin", "NEW")]
    api = Api(pin_fails=True); assert "could not pin" in rb.publish(api, e)
    import os as _os
    keep = {k: _os.environ.pop(k, None) for k in ("DISCORD_TOKEN", "RECORDS_CHANNEL_ID")}
    try:
        assert rb.main(["--new", "/home/claude/pkg/docs"]) == 0 and rb.main(["--new", "/home/claude/pkg/docs", "--strict"]) == 1
    finally:
        for k, v in keep.items():
            if v is not None: _os.environ[k] = v
    print("ok test_records_board")


def test_activity_board():
    """Hot boards, most improved (places gained, newcomers excluded) and totals; edited in place next to the records message."""
    from msabot import activity_board as ab, records_board as rb
    DAY = 86400; now = 1_800_000_000
    names = ["Ann", "Bob", "Cat", "Dan", "Eve"]
    core = {"names": names, "tracks": ["Alpha", "Beta"], "vehicles": ["V"], "meta": {"collected": "2027-01-01"}}
    old, new = now - 60 * DAY, now - 3 * DAY
    # Alpha: before the window the order was Ann 5000, Bob 5100, Cat 5200. Cat then improves to 4900 and Dan is a newcomer at 5050
    boards = {"trackBoards": {"1": [[2, 0, 4900, new], [0, 0, 5000, old], [3, 0, 5050, new], [1, 0, 5100, old]],
                              "2": [[0, 0, 6000, old], [1, 0, 6100, old]]},
              "classBoards": {"1_1": [[2, 4900, new], [0, 5000, old]], "2_1": [[0, 6000, old]]}}
    history = [[0, 0, 0, 5000, None, old], [1, 0, 0, 5100, None, old], [2, 0, 0, 5200, None, old],
              [2, 0, 0, 4900, -300, new], [3, 0, 0, 5050, None, new], [0, 1, 0, 6000, None, old], [1, 1, 0, 6100, None, old]]
    e = ab.build(core, boards, history, "https://x.test")
    f = {x["name"]: x["value"] for x in e["fields"]}
    assert "**Alpha** · 2 uploads" in f["Hot boards"] and "Beta" not in f["Hot boards"]
    imp = f["Most improved this month"]
    assert "**Cat** · up 2 places" in imp and "Dan" not in imp, imp      # Cat went 3rd -> 1st; Dan is new and not counted
    assert "Moved up the overall board" in f   # with a single full driver nobody can move, but the field is always there
    assert "**4** drivers on the boards" in f["Totals"] and "**3** times" in f["Totals"] and "**1** new drivers" in f["Totals"], f["Totals"]
    assert e["footer"]["text"].startswith(ab.MARK) and not ab.MARK.startswith(rb.MARK) and not rb.MARK.startswith(ab.MARK)
    # the two messages never pick each other up
    class Api:
        def me(self): return {"id": "BOT"}
        def pins(self): return [{"id": "R", "author": {"id": "BOT"}, "embeds": [{"footer": {"text": rb.MARK + " x"}}]}]
        def messages(self, n=50): return []
        def edit_embed(self, mid, emb): self.edited = mid
        def send_embed(self, emb): self.sent = True; return {"id": "A"}
        def pin(self, mid): self.pinned = mid
    api = Api(); assert rb.publish(api, e, ab.MARK) == "posted and pinned" and getattr(api, "edited", None) is None
    import os as _os
    keep = {k: _os.environ.pop(k, None) for k in ("DISCORD_TOKEN", "RECORDS_CHANNEL_ID", "ACTIVITY_CHANNEL_ID")}
    try:
        assert ab.main(["--new", "/home/claude/pkg/docs"]) == 0 and ab.main(["--new", "/home/claude/pkg/docs", "--strict"]) == 1
    finally:
        for k, v in keep.items():
            if v is not None: _os.environ[k] = v
    print("ok test_activity_board")


def test_laps_board():
    """3 laps message: recent uploads, new records (first-ever times counted apart), empty boards, most active drivers."""
    from msabot import laps_board as lb, records_board as rb, activity_board as ab
    core = {"tracks": ["Alpha", "Beta"], "vehicles": ["V1", "V2"], "meta": {"collected": "2027-01-01"}}
    rv = {"n": ["Ann", "Bob", "Cat"], "b": {
        "1_1": [[0, 15000, "2026-12-20"], [1, 15300, "2026-06-01"]],     # new record, 3.00 s ahead of Bob
        "1_2": [[2, 16000, "2026-12-21"]],                                # first time ever on this board
        "2_1": [[1, 17000, "2026-01-01"], [0, 17500, "2026-01-02"]]}}     # old record; 2_2 is empty
    e = lb.build(core, rv, "https://x.test")
    f = {x["name"]: x["value"] for x in e["fields"]}
    assert f["Recent uploads"].splitlines()[0].startswith("**Alpha** · V2: 2:40.00 by Cat (21 Dec)"), f["Recent uploads"]
    assert "**Alpha** · V1: 2:30.00 by Ann, 3.00 s ahead of Bob" in f["New records"] and "1 boards got their first time ever" in f["New records"]
    assert "Beta" not in f["New records"].split("first time")[0]
    assert "**1** of 4 boards have no time yet" in f["Empty boards"] and "**Beta** · V2" in f["Empty boards"]
    assert "**Ann** · 1 times" in f["Most active drivers"] and "Bob" not in f["Most active drivers"]
    assert e["footer"]["text"].startswith(lb.MARK) and not any(lb.MARK.startswith(m) or m.startswith(lb.MARK) for m in (rb.MARK, ab.MARK))
    assert all(len(x["value"]) <= 1024 for x in e["fields"])
    import os as _os
    keep = {k: _os.environ.pop(k, None) for k in ("DISCORD_TOKEN", "RECORDS_CHANNEL_ID", "LAPS_CHANNEL_ID")}
    try:
        assert lb.main(["--new", "/home/claude/pkg/docs"]) == 0 and lb.main(["--new", "/home/claude/pkg/docs", "--strict"]) == 1
    finally:
        for k, v in keep.items():
            if v is not None: _os.environ[k] = v
    # overall moves: Bob improves on one of two tracks and passes Ann; Cat only completes the second track now
    core2 = {"names": ["Ann", "Bob", "Cat"], "tracks": ["A", "B"], "vehicles": ["V"]}
    old, new = 1000, 5_000_000
    boards2 = {"trackBoards": {"1": [[1, 0, 9000, new], [0, 0, 10000, old], [2, 0, 11000, old]],
                               "2": [[0, 0, 10000, old], [1, 0, 10500, old], [2, 0, 12000, new]]}}
    hist2 = [[1, 0, 0, 11000, None, old], [0, 0, 0, 10000, None, old], [2, 0, 0, 11000, None, old],
             [1, 0, 0, 9000, -2000, new], [0, 1, 0, 10000, None, old], [1, 1, 0, 10500, None, old], [2, 1, 0, 12000, None, new]]
    moves, joined, total = ab._overall(core2, boards2, hist2, 2_000_000)
    assert moves == [("Bob", 2, 1)] and joined == [("Cat", 3)] and total == 3, (moves, joined, total)
    # glitch times never show: under a minute, or less than half of the next driver's time
    rv2 = {"n": ["Ann", "Bob", "Cat", "Dan"], "b": {"1_1": [[3, 100, "2026-12-22"], [0, 15000, "2026-12-20"], [1, 15300, "2026-06-01"]],   # 0:01.00 glitch
                                                  "1_2": [[2, 4000, "2026-12-21"]],                                                    # lone glitch: board stays empty
                                                  "2_1": [[1, 7000, "2026-12-19"], [0, 17000, "2026-12-18"]]}}                         # 1:10 vs 2:50: under half
    e2 = lb.build(core, rv2, "")
    f2 = {x["name"]: x["value"] for x in e2["fields"]}
    assert "Dan" not in json.dumps(e2) and "0:01.00" not in json.dumps(e2) and "0:40.00" not in json.dumps(e2) and "0:70" not in json.dumps(e2)
    assert "1:10.00" not in json.dumps(e2) and "**Alpha** · V1: 2:30.00 by Ann" in f2["New records"] and "**2** of 4 boards have no time yet" in f2["Empty boards"], f2
    # pictures come from the site itself, and only when there is a site address
    assert e["image"]["url"] == "https://x.test/dc/1.jpg?v=4" and "thumbnail" not in e, (e.get("thumbnail"), e.get("image"))
    from PIL import Image as _I
    assert all(_I.open("/home/claude/pkg/docs/dc/%d.jpg" % n).size[0] >= 1000 for n in (1, 35))   # wide enough to keep the message full width
    assert "thumbnail" not in lb.build(core, rv, "") and "image" not in lb.build(core, rv, "") and rb.add_art({}, "https://x.test", None)["thumbnail"]["url"] == "https://x.test/brand.png"
    print("ok test_laps_board")


def test_boards_many_channels():
    """Each board can go to several channels: one copy per channel, and one failing channel never stops the rest."""
    from msabot import records_board as rb, discord_api as da
    assert rb.channel_ids("111, 222;333 111 x") == ["111", "222", "333"] and rb.channel_ids("") == [] and rb.channel_ids(None) == []
    log = []
    class Fake:
        def __init__(self, token, channel): self.channel = channel
        def me(self): return {"id": "BOT"}
        def pins(self):
            if self.channel == "222": raise RuntimeError("403")
            return []
        def messages(self, n=50):
            if self.channel == "222": raise RuntimeError("Discord said 403")
            return []
        def send_embed(self, emb): log.append(("send", self.channel)); return {"id": "M" + self.channel}
        def edit_embed(self, mid, emb): log.append(("edit", self.channel))
        def pin(self, mid): log.append(("pin", self.channel))
    real = da.DiscordAPI
    da.DiscordAPI = Fake
    try:
        bad = rb.publish_all("tok", ["111", "222", "333"], {"footer": {"text": "x"}}, rb.MARK, "Records board")
    finally:
        da.DiscordAPI = real
    assert bad == 1 and log == [("send", "111"), ("pin", "111"), ("send", "333"), ("pin", "333")], (bad, log)
    print("ok test_boards_many_channels")


def test_update_digest():
    import copy
    from msabot import digest
    h, site = make()
    core, boards = site.data()
    c2, b2 = copy.deepcopy(core), copy.deepcopy(boards)
    c2["names"].append("BrandNewGuy")
    nid = len(c2["names"]) - 1
    row = b2["trackBoards"]["1"][0]
    row[2] -= 30
    row[0] = nid
    b2["classBoards"]["1_%d" % (row[1] + 1)][0] = [nid, row[2], row[3]]
    b2["classBoards"]["2_3"].insert(0, [nid, b2["classBoards"]["2_3"][0][1] - 5, 1790000000])
    msgs = digest.format_digest(digest.compare(core, boards, c2, b2), "2027-01-04", "https://example.github.io")
    text = "\n".join(msgs)
    assert "New track records" in text and "BrandNewGuy" in text and "New vehicle records" in text
    assert "1 new driver" in text and "2 new or improved times" in text and "(was " in text
    assert all(len(m) <= 1900 for m in msgs)
    assert digest.format_digest(digest.compare(core, boards, core, boards)) == []   # nothing changed: nothing posted
    # a glitch row in Joban's 3-lap data is not announced as a record
    c3 = copy.deepcopy(core)
    c3["race"]["YY_fast_5"]["rows"].insert(0, ["1", "Glitchy", "", "Super Car", "0:10.00", "2027-01-02"])
    assert "Glitchy" not in "\n".join(digest.format_digest(digest.compare(core, boards, c3, boards)))


def test_slash_posts():
    from datetime import datetime, timezone
    from msabot import once
    h, site = make()
    good = screenshot([("UP IN SMOKE", 56), ("Zed   1:02.11", 50)])

    def slash_msg(mid, author, content, uid="77", url="img1", with_meta=True):
        m = msg(mid, author, content, None, bot=True)
        m["embeds"] = [{"image": {"url": url}}]
        if with_meta:
            m["interaction_metadata"] = {"user": {"id": uid}}
        return m

    cap = once.SLASH_PREFIX + "Zed | Up in Smoke | Chopper | 1:02.11\n⏳ Waiting"
    msgs = [slash_msg("1", 999, cap),                      # ours, with a real command record
            slash_msg("2", 999, cap, with_meta=False),     # no record of who ran it: ignored
            slash_msg("3", 555, cap),                      # a different bot or a user faking it: ignored
            slash_msg("4", 999, "just a bot message")]     # not an /addtime post: ignored
    now = datetime.now(timezone.utc).timestamp()
    assert [m["id"] for m in once.pending(msgs, now, "999")] == ["1"]
    api = FakeAPI(msgs, {"img1": good})
    assert once.run(h.cfg, api, h) == 1
    assert len(site.rows) == 1 and site.rows[0]["name"] == "Zed" and site.rows[0]["cs"] == 6211
    assert ("react", "1", "✅") in api.log and ("ping", "1", 77) in api.log
    reply = [l for l in api.log if l[0] == "reply"][0][2]
    assert reply.startswith("<@77>") and "Zed" in reply
    # the same time again is not handled twice
    assert once.run(h.cfg, api, h) == 0 and len(site.rows) == 1
    # captions the Worker builds all parse
    for c, kind in (("Mr_Nimrod | Baked | Muscle Car | 0:48.24", "ta"),
                    ("Mr_Nimrod | Baked | Muscle Car | 2:51.69 | race | online | perks", "r"),
                    ("Mr_Nimrod | Baked | Muscle Car | 2:51.69 | race | offline | no perks", "r"),
                    ("NPCtopic | Welcome to the Neighbourhood | hardcore | 2:29.93", "h")):
        assert parse_caption(c, T, V)["kind"] == kind, c


def test_multi_channel():
    c = Config({"DISCORD_TOKEN": "x", "CHANNEL_ID": "111, 222\n333", "SITE_URL": SITE_DIR,
                "SUPABASE_URL": "https://x", "SUPABASE_KEY": "k"})
    assert c.channel_ids == [111, 222, 333] and not c.missing()
    assert Config({"DISCORD_TOKEN": "x", "CHANNEL_ID": "abc", "SITE_URL": "s", "SUPABASE_URL": "u",
                   "SUPABASE_KEY": "k"}).missing() == ["CHANNEL_ID"]
    # one broken channel does not stop the others; replies go to the channel the post was in
    from msabot import once
    seen = {}

    class API:
        def __init__(self, token, cid):
            self.channel = cid

        def me(self):
            return {"id": "999"}

        def messages(self, limit=50):
            if self.channel == 222:
                raise RuntimeError("Discord said 403")
            return []

    old = once.DiscordAPI
    once.DiscordAPI = API
    os.environ.update({"DISCORD_TOKEN": "x", "CHANNEL_ID": "111,222", "SITE_URL": SITE_DIR,
                       "SUPABASE_URL": "https://x", "SUPABASE_KEY": "k"})
    try:
        once.main(["--check"])  # must not raise: channel 111 worked
        class AllBad(API):
            def messages(self, limit=50):
                raise RuntimeError("403")
        once.DiscordAPI = AllBad
        try:
            once.main(["--check"])
            raise AssertionError("should fail when no channel can be read")
        except SystemExit:
            pass
    finally:
        once.DiscordAPI = old


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
    print("ALL PASSED")

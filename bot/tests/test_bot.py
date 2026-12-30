import io
import json
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from PIL import Image, ImageDraw, ImageFont

from msabot.config import Config
from msabot.handler import Handler
from msabot.parse import ParseError, parse_caption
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
    # a faster time replaces it (the site keeps the best)
    faster = h.handle(1, cap.replace("0:49.99", "0:48.10"), [screenshot([("WELCOME TO THE NEIGHBOURHOOD", 56), ("Numinexx 0:48.10", 50)])])
    assert faster.ok and "was 0:49.99" in faster.text and len(site.rows) == 2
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
    img = screenshot([("RACE RESULTS", 56), ("1   [BYE] Numinexx     2:04.96", 50), ("2   [BYE] Numinexx (1)  Disqualified", 50)])
    cap = "Numinexx | Up in Smoke | Super Car | 2:04.96 | race | online | perks"
    r = h.handle(1, cap, [img])
    assert r.ok, r.text
    assert site.rows[-1]["kind"] == "r" and site.rows[-1]["online"] == "Y" and site.rows[-1]["perks"] == "Y"
    assert "2:04.96" in r.text and "```" in r.text, r.text
    # a time attack caption without race words still works and does not touch the race board
    no_mode = h.handle(2, "Numinexx | Up in Smoke | Super Car | 2:04.96 | race", [img])
    assert not no_mode.ok and "Online or Offline" in no_mode.text
    # wrong time on the screen: nothing added
    n = len(site.rows)
    bad = h.handle(3, cap.replace("2:04.96", "2:03.00").replace("Numinexx", "Other"), [img])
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
    assert "Added **0:49.99**" in replies["1"] and "nothing was added" in replies["2"] and "Route 666 times bot" in replies["6"]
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

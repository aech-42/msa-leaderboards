"""All of the bot's decisions, with no Discord code, so it can be tested on its own."""
import time
from dataclasses import dataclass

from . import board as boardmod
from .parse import ParseError, fmt_cs, parse_caption


def default_verify(*args, **kwargs):
    """Loaded on first use, so the quick 'any new posts?' check doesn't need the image libraries."""
    from .verify import verify
    return verify(*args, **kwargs)

TIPS = ("Tips: use the full screen with nothing covering it, make sure the track name or your driver name "
        "is visible next to the time, and a screenshot is better than a photo of the TV.")


@dataclass
class Reply:
    ok: bool
    text: str
    rank: int = None  # where the new time landed on its board, when it was added


class Handler:
    def __init__(self, cfg, site, verify_fn=default_verify, clock=time.time):
        self.cfg, self.site, self.verify, self.clock = cfg, site, verify_fn, clock
        self.recent = {}

    def _rate_limited(self, user_id):
        now = self.clock()
        q = [t for t in self.recent.get(user_id, []) if now - t < 3600]
        if len(q) >= self.cfg.max_per_hour:
            self.recent[user_id] = q
            return True
        q.append(now)
        self.recent[user_id] = q
        return False

    def _link(self, p):
        """A line linking to the exact board on the site, like #tracks/14/12 for Big Rig on Road Warriors."""
        base = self.cfg.site_url
        if not base.startswith("http"):
            return ""
        if p["kind"] == "h":
            frag, text = "hardcore/%d" % p["track"], "%s hardcore" % p["track_name"]
        elif p["kind"] == "r":
            frag = "races/%d/%s%s" % (p["track"], p["on"], p["pk"])
            text = "%s 3 laps" % p["track_name"]
        else:
            frag = "tracks/%d/%d" % (p["track"], p["vehicle"])
            text = "%s on %s" % (p["vehicle_name"], p["track_name"])
        return "\n[Open the %s leaderboard on Route 666](<%s/#%s>)" % (text, base, frag)

    def handle(self, user_id, caption, images):
        core, _ = self.site.data()
        try:
            p = parse_caption(caption, core["tracks"], core["vehicles"])
        except ParseError as e:
            return Reply(False, str(e))
        if not images:
            return Reply(False, "Attach the screenshot to the same message.")
        if self._rate_limited(user_id):
            return Reply(False, "That's a lot of screenshots in an hour. Try again a bit later.")

        race = p["kind"] == "r"
        added = self.site.added_times()
        hard = p["kind"] == "h"
        if hard:
            before = self.site.hardcore_board(p["track"], added)
            label = "%s · Hardcore" % p["track_name"]
        elif race:
            before = self.site.race_board(p["track"], p["on"], p["pk"], added)
            label = "%s · 3 laps · %s · %s" % (p["track_name"], "Online" if p["on"] == "Y" else "Offline",
                                              "with perks" if p["pk"] == "Y" else "no perks")
        else:
            before = self.site.board(p["track"], p["vehicle"], added)
            label = "%s · %s" % (p["track_name"], p["vehicle_name"])
        mine = next((c for n, c in before if n.lower() == p["name"].lower()), None)
        if mine is not None and mine <= p["cs"]:
            text = ("**%s** already has **%s** on %s, which is as fast or faster than **%s**, so I haven't added it.\n" %
                    (p["name"], fmt_cs(mine), label, fmt_cs(p["cs"])))
            if p["kind"] == "ta":
                ov = self.site.overall(p["track"], added)
                low = p["name"].lower()
                ov_rank = next(((i + 1, len(ov)) for i, (n, c) in enumerate(ov) if n.lower() == low), None)
                text += boardmod.mini_board(before, p["name"], mine, p["track_name"], p["vehicle_name"], ov_rank)
            else:
                text += boardmod.mini_board(before, p["name"], mine, label, "")
            return Reply(False, text + self._link(p))

        best = None
        for data in images[:3]:
            r = self.verify(data, p["cs"], p["track_name"], p["name"], p["kind"], self.cfg.verify_mode)
            if best is None or (r.time_found, r.context_found) > (best.time_found, best.context_found):
                best = r
            if r.ok:
                break
        if not best.ok:
            if best.notes:
                why = " ".join(best.notes)
            elif not best.time_found:
                why = "I couldn't find **%s** in your picture." % fmt_cs(p["cs"])
            else:
                why = ("I found %s, but I couldn't confirm that it belongs to the track or driver you named." %
                       fmt_cs(p["cs"]))
            return Reply(False, why + " I only add a time when I'm sure, so nothing was added. " + TIPS)

        try:
            self.site.post_time(p["name"], p["track"], 1 if hard else p["vehicle"], p["cs"], p["kind"], p.get("on"), p.get("pk"))
        except Exception as e:
            return Reply(False, "I read your screenshot fine but couldn't save it (%s). Please try again in a minute." % e)

        new = {"name": p["name"], "track": p["track"], "vehicle": p["vehicle"], "cs": p["cs"], "kind": p["kind"]}
        if race:
            new["online"], new["perks"] = p["on"], p["pk"]
        if hard:
            new["vehicle"] = 1
        added2 = added + [new]
        head = "Added time **%s** for **%s** onto Route 666." % (fmt_cs(p["cs"]), p["name"])
        if mine is not None:
            head = "Added time **%s** for **%s** onto Route 666 (was %s)." % (fmt_cs(p["cs"]), p["name"], fmt_cs(mine))
        if hard:
            after = self.site.hardcore_board(p["track"], added2)
            body = boardmod.mini_board(after, p["name"], p["cs"], label, "")
        elif race:
            after = self.site.race_board(p["track"], p["on"], p["pk"], added2)
            body = boardmod.mini_board(after, p["name"], p["cs"], label, "")
        else:
            after = self.site.board(p["track"], p["vehicle"], added2)
            ov = self.site.overall(p["track"], added2)
            low = p["name"].lower()
            ov_rank = next(((i + 1, len(ov)) for i, (n, c) in enumerate(ov) if n.lower() == low), None)
            body = boardmod.mini_board(after, p["name"], p["cs"], p["track_name"], p["vehicle_name"], ov_rank)
        low = p["name"].lower()
        rank = next((i + 1 for i, (n, c) in enumerate(after) if n.lower() == low), None)
        return Reply(True, head + "\n" + body + self._link(p), rank)

"""All of the bot's decisions, with no Discord code, so it can be tested on its own."""
import time
from dataclasses import dataclass

from . import board as boardmod
from .parse import ParseError, fmt_cs, parse_caption
from .site import too_fast
from .verify_consts import NPC_MIN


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

    def _before(self, p, added):
        """The board the time would go on, its label, and the driver's current time there (or None)."""
        if p["kind"] == "h":
            before = self.site.hardcore_board(p["track"], added)
            label = "%s · Hardcore" % p["track_name"]
        elif p["kind"] == "r":
            before = self.site.race_board(p["track"], p["on"], p["pk"], added)
            label = "%s · 3 laps · %s · %s" % (p["track_name"], "Online" if p["on"] == "Y" else "Offline",
                                              "with perks" if p["pk"] == "Y" else "no perks")
        else:
            before = self.site.board(p["track"], p["vehicle"], added)
            label = "%s · %s" % (p["track_name"], p["vehicle_name"])
        mine = next((c for n, c in before if n.lower() == p["name"].lower()), None)
        return before, label, mine

    def _wr(self, p, added):
        """Lines giving the current world record for the board the time is on (Joban's data plus the site's)."""
        def line(label, name, cs, extra=""):
            mine = name.lower() == p["name"].lower() and cs == p["cs"]
            return "\n🏆 **%s:** %s by **%s**%s%s" % (label, fmt_cs(cs), name, extra,
                                                   " — that's your time!" if mine else "")
        try:
            if p["kind"] == "ta":
                b = self.site.board(p["track"], p["vehicle"], added)
                return line("WR, %s on %s" % (p["vehicle_name"], p["track_name"]), *b[0]) if b else ""
            if p["kind"] == "h":
                b = self.site.hardcore_board(p["track"], added)
                return line("Hardcore WR, %s" % p["track_name"], *b[0]) if b else ""
            best, cls = self.site.race_records(p["track"], p["on"], p["pk"], p["vehicle_name"], added)
            out = ""
            if best:
                out += line("WR on this 3-lap board", best[0], best[1], " (%s)" % best[2] if best[2] else "")
            if cls and cls != best:
                out += line("WR in a %s on this board" % p["vehicle_name"], cls[0], cls[1])
            return out
        except Exception:
            return ""  # the record line is a bonus: never lose the reply over it

    def _already(self, p, added, before, label, mine):
        text = ("**%s** already has **%s** on %s, which is as fast or faster than **%s**, so I haven't added it.\n" %
                (p["name"], fmt_cs(mine), label, fmt_cs(p["cs"])))
        if p["kind"] == "ta":
            ov = self.site.overall(p["track"], added)
            low = p["name"].lower()
            ov_rank = next(((i + 1, len(ov)) for i, (n, c) in enumerate(ov) if n.lower() == low), None)
            text += boardmod.mini_board(before, p["name"], mine, p["track_name"], p["vehicle_name"], ov_rank)
        else:
            text += boardmod.mini_board(before, p["name"], mine, label, "")
        return Reply(False, text + self._wr(p, added) + self._link(p))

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

        added = self.site.added_times()
        before, label, mine = self._before(p, added)
        refuse = mine is not None and mine <= p["cs"]
        if refuse and p["kind"] != "ta":
            return self._already(p, added, before, label, mine)
        # (a plain time attack caption that looks slower than the driver's time attack record may really be a
        # race results screen, so that case is checked as a race below before refusing)

        # A time attack caption on a RACE RESULTS screen is a 3-lap time:
        # online, with perks, unless the caption says otherwise.
        kinds = ["rr"] if refuse else [p["kind"]] + (["r"] if p["kind"] == "ta" else [])
        best, first_best = None, None
        orig_kind, npcs = p["kind"], 0
        for kind in kinds:
            best = None
            for data in images[:3]:
                r = self.verify(data, p["cs"], p["track_name"], p["name"], kind, self.cfg.verify_mode)
                if best is None or (r.time_found, r.context_found) > (best.time_found, best.context_found):
                    best = r
                if r.ok:
                    break
            npcs = max(npcs, getattr(best, "npcs", 0))
            if orig_kind == "ta" and npcs >= NPC_MIN:
                # the usual Hardcore opponents are listed: this is not a 3-lap race, so don't file it as one
                return Reply(False, "This looks like a **Hardcore** results screen (it lists the usual Hardcore "
                             "opponents), not a 3-lap race or a time attack, so I haven't added anything. Post it again "
                             "with the word **hardcore** in the caption, like `Name | Track | hardcore | %s`." % fmt_cs(p["cs"]))
            if first_best is None:
                first_best = best
            if best.ok:
                if kind in ("r", "rr") and p["kind"] == "ta":
                    p = dict(p, kind="r", on="Y", pk="Y", assumed=True)
                    before, label, mine = self._before(p, added)
                break
        if not best.ok and refuse:
            return self._already(p, added, before, label, mine)  # not a race screen either
        if not best.ok:
            best = first_best
            if best.notes:
                why = " ".join(best.notes)
            elif not best.time_found:
                why = "I couldn't find **%s** in your picture." % fmt_cs(p["cs"])
            else:
                why = ("I found %s, but I couldn't confirm that it belongs to the track or driver you named." %
                       fmt_cs(p["cs"]))
            return Reply(False, why + " I only add a time when I'm sure, so nothing was added. " + TIPS)

        race = p["kind"] == "r"
        hard = p["kind"] == "h"
        if mine is not None and mine <= p["cs"]:  # only possible when the picture turned it into a race time
            return self._already(p, added, before, label, mine)

        top = before[0][1] if before else 0
        if too_fast(p["cs"], top, 9000 if race else 2500):
            return Reply(False, "**%s** is more than 20%% faster than the current best on %s (%s), so I think the time "
                         "is wrong and I haven't added it. Please check it." % (fmt_cs(p["cs"]), label, fmt_cs(top)) if top else
                         "**%s** is too fast to be a real time, so I haven't added it." % fmt_cs(p["cs"]))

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
        if race and p.get("assumed"):
            head += "\n_This is a 3-lap race time. As you didn't say otherwise, I put it under Online, with perks._"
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
        tail = "\n-# Wrong time? React with 🗑️ under this message to remove it." if self.cfg.delete_secret else ""
        return Reply(True, head + "\n" + body + self._wr(p, added2) + self._link(p) + tail, rank)

    def remove(self, caption, assumed_race=False):
        """Takes back a time this bot added, from the caption of the post it came from. Returns the reply text."""
        core, _ = self.site.data()
        try:
            p = parse_caption(caption, core["tracks"], core["vehicles"])
        except ParseError:
            return "I couldn't work out which time that was, so nothing was removed."
        if assumed_race and p["kind"] == "ta":
            p = dict(p, kind="r", on="Y", pk="Y")
        n = self.site.delete_time(p["name"], p["track"], 1 if p["kind"] == "h" else p["vehicle"], p["cs"],
                                  p["kind"], p.get("on"), p.get("pk"))
        if not n:
            return "That time is no longer on Route 666, so there was nothing to remove."
        return "Removed the time **%s** for **%s** from Route 666." % (fmt_cs(p["cs"]), p["name"])

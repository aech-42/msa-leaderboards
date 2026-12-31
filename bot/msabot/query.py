"""Answers the /leaderboard, /records and /empty slash commands: reads the same merged boards the site shows
(Joban's data plus times added on Route 666) and turns them into Discord messages."""
from .board import _short
from .parse import fmt_cs

LIMIT = 1850      # characters per Discord message (the limit is 2000)
FULL_CAP = 150    # rows in a "full" leaderboard, so one command can't flood a channel
MAX_MESSAGES = 6
ANY = "any"


class QueryError(Exception):
    pass


def _find(options, text, what):
    for i, o in enumerate(options):
        if o.lower() == str(text).strip().lower():
            return i + 1
    raise QueryError("I don't know that %s: %s" % (what, text))


def _chunks(lines, head="", foot=""):
    """Packs lines into messages of at most LIMIT characters; the head goes on the first, the foot on the last."""
    msgs, cur = [], head
    for ln in lines:
        if len(cur) + len(ln) + 1 > LIMIT and cur.strip():
            msgs.append(cur)
            cur = ""
        cur += ln + "\n"
    if foot:
        if len(cur) + len(foot) > LIMIT:
            msgs.append(cur)
            cur = ""
        cur += foot
    msgs.append(cur)
    return [m.rstrip("\n") for m in msgs if m.strip()]


def _board_messages(title, board, size, link, vehicles=False, note=""):
    """A leaderboard as one or more messages. board: [(name, cs[, vehicle])] fastest first."""
    total = len(board)
    if total == 0:
        return ["**%s** — no times yet.\n%s" % (title, link)]
    cap = FULL_CAP if not size else size
    shown = board[:cap]
    lead = board[0][1]
    lines = []
    for i, row in enumerate(shown):
        gap = "" if i == 0 else "+%.2f" % ((row[1] - lead) / 100)
        extra = "  %s" % row[2] if vehicles and len(row) > 2 else ""
        lines.append("%3d  %-18s %9s  %8s%s" % (i + 1, _short(row[0]), fmt_cs(row[1]), gap, extra))
    if total > len(shown) or not size and total > FULL_CAP:
        what = "Top %d of %d drivers" % (len(shown), total) if size else "First %d of %d drivers" % (len(shown), total)
    else:
        what = "%d driver%s" % (total, "" if total == 1 else "s")
    head = "**%s** — %s\n" % (title, what)
    tail = ""
    if total > len(shown):
        tail = "\n…and %d more on the site." % (total - len(shown))
    block_size = 28  # rows per message keeps each one comfortably under the limit
    msgs = []
    for k in range(0, len(lines), block_size):
        body = "```\n" + "\n".join(lines[k:k + block_size]) + "\n```"
        msgs.append((head if k == 0 else "") + body)
    msgs[-1] += tail + ("\n" if tail else "") + link + ("\n" + note if note else "")
    return msgs[:MAX_MESSAGES]


class Query:
    def __init__(self, site):
        self.site = site

    def _link(self, path):
        base = (self.site.cfg.site_url or "").rstrip("/")
        return "[Open this on Route 666](<%s/#%s>)" % (base, path) if base.startswith("http") else ""

    def answer(self, caption):
        """caption looks like `top | ta | Up in Smoke | Super Car | 10`. Returns a list of messages."""
        parts = [p.strip() for p in caption.split("|")]
        kind = parts[0].lower()
        core, _ = self.site.data()
        added = self.site.added_times()
        tracks, vehicles = core["tracks"], core["vehicles"]
        if kind == "top":
            return self._top(parts[1:], core, added)
        if kind == "records":
            return self._records(parts[1:], tracks, vehicles, added)
        if kind == "empty":
            return self._empty(parts[1:], tracks, vehicles, added)
        if kind == "driver":
            return self._driver(parts[1], core, added)
        if kind == "tiers":
            return self._tiers(parts[1:], tracks, vehicles, added)
        raise QueryError("I don't know that command.")

    # ---- /driver ----
    def _find_driver(self, text, core, added):
        names = {}
        for n in core["names"]:
            names.setdefault(n.lower(), n)
        for a in added:
            names.setdefault(str(a["name"]).lower(), str(a["name"]))
        q = text.strip().lower()
        if q in names:
            return names[q]
        part = [n for k, n in names.items() if q and (k.startswith(q) or q in k)]
        if len(part) == 1:
            return part[0]
        try:
            from rapidfuzz import process
            close = [m[0] for m in process.extract(q, list(names), limit=4, score_cutoff=70)]
        except Exception:
            close = []
        guess = [names[c] for c in close] if close else part[:4]
        raise QueryError("I couldn't find a driver called **%s**.%s" % (
            text, (" Did you mean: %s?" % ", ".join("**%s**" % g for g in guess[:4])) if guess else
            " Check the spelling, as it appears on the leaderboards."))

    def _driver(self, text, core, added):
        tracks, vehicles = core["tracks"], core["vehicles"]
        who = self._find_driver(text, core, added)
        low = who.lower()
        pos = {}            # track -> (place, of, cs)
        t_rec, c_rec, r_rec, h_rec = [], 0, [], []
        for t in range(1, len(tracks) + 1):
            ov = self.site.overall(t, added)
            for i, (n, c) in enumerate(ov):
                if n.lower() == low:
                    pos[t] = (i + 1, len(ov), c)
                    break
            if ov and ov[0][0].lower() == low:
                t_rec.append(tracks[t - 1])
            for v in range(1, len(vehicles) + 1):
                b = self.site.board(t, v, added)
                if b and b[0][0].lower() == low:
                    c_rec += 1
            rb = self.site.race_board(t, "Y", "Y", added)
            if rb and rb[0][0].lower() == low:
                r_rec.append(tracks[t - 1])
            hb = self.site.hardcore_board(t, added)
            if hb and hb[0][0].lower() == low:
                h_rec.append(tracks[t - 1])
        pct = {t: p[0] / p[1] * 100 for t, p in pos.items()}
        country = (core.get("countries") or {}).get(who, "")
        head = "**%s**%s\n" % (who, " (%s)" % country.upper() if country else "")
        if not pos:
            return [head + "No time attack times on the leaderboards yet.\n" + self._link("racers")]
        lines = []
        if len(pos) >= 3:
            avg = sum(pct.values()) / len(pct)
            tier = "Big Dog" if avg <= 15 else "Tyler" if avg <= 40 else "Mash"
            lines.append("**Tier: %s** — top %d%% on average across %d tracks" % (tier, max(1, round(avg)), len(pos)))
        else:
            lines.append("**Tier:** none yet, it needs times on 3 tracks (%d so far)" % len(pos))
        lines.append("**Tracks done:** %d of %d" % (len(pos), len(tracks)))
        if len(pos) == len(tracks):
            tot = sum(p[2] for p in pos.values())
            # only drivers with a time on every track are ranked
            full = {}
            for t in range(1, len(tracks) + 1):
                for n, c in self.site.overall(t, added):
                    full.setdefault(n.lower(), []).append(c)
            ranked = sorted(sum(v) for v in full.values() if len(v) == len(tracks))
            lines.append("**Overall:** #%d of %d drivers with all %d tracks (total %s)" % (ranked.index(tot) + 1, len(ranked), len(tracks), fmt_cs(tot)))
        else:
            lines.append("**Overall:** not ranked, it needs a time on all %d tracks" % len(tracks))
        def lst(x, cap=6):
            return ", ".join(x[:cap]) + (" and %d more" % (len(x) - cap) if len(x) > cap else "")
        rec = []
        if t_rec:
            rec.append("%d track record%s (any vehicle): %s" % (len(t_rec), "" if len(t_rec) == 1 else "s", lst(t_rec)))
        if c_rec:
            rec.append("%d vehicle record%s" % (c_rec, "" if c_rec == 1 else "s"))
        if r_rec:
            rec.append("%d 3-lap record%s: %s" % (len(r_rec), "" if len(r_rec) == 1 else "s", lst(r_rec)))
        if h_rec:
            rec.append("%d hardcore record%s: %s" % (len(h_rec), "" if len(h_rec) == 1 else "s", lst(h_rec)))
        lines.append("**Records held:** " + ("; ".join(rec) if rec else "none"))
        order = sorted(pos, key=lambda t: (pct[t], pos[t][0]))
        def fmt_t(t):
            p = pos[t]
            return "%s #%d of %d (%s)" % (tracks[t - 1], p[0], p[1], fmt_cs(p[2]))
        if len(order) >= 2:
            k = min(3, len(order) // 2) or 1
            lines.append("**Best tracks:** " + "; ".join(fmt_t(t) for t in order[:k]))
            lines.append("**Weakest tracks:** " + "; ".join(fmt_t(t) for t in order[::-1][:k]))
        else:
            lines.append("**Track:** " + fmt_t(order[0]))
        lines.append("_Positions are on each track's board of every driver's best time in any vehicle._")
        return _chunks(lines, head, self._link("racers"))

    # ---- /tierlist ----
    def _tiers(self, a, tracks, vehicles, added):
        """Vehicle tier list from the class records, cut the same way as the Tiers tab on the site."""
        race = a[0].lower() == "race"
        cuts = [4, 8, 12, 16, 20] if race else [2.5, 5, 7.5, 10, 12.5]
        names = ["S", "A", "B", "C", "D", "F"]

        def records(t):
            out = []
            for v in range(1, len(vehicles) + 1):
                b = self.site.race_class_board(t, v, added) if race else self.site.board(t, v, added)
                out.append(b[0][1] if b else None)
            return out

        def gaps(t):
            r = records(t)
            fast = min((x for x in r if x), default=None)
            return [None if not x else x / fast - 1 for x in r]

        what = "online 3-lap race records (with perks)" if race else "time attack records"
        if a[1].lower() == ANY:
            t, title = 0, "Overall"
            sums, counts = [0.0] * len(vehicles), [0] * len(vehicles)
            for k in range(1, len(tracks) + 1):
                for i, g in enumerate(gaps(k)):
                    if g is not None:
                        sums[i] += g
                        counts[i] += 1
            need = 5 if race else 1
            rows = [(i, sums[i] / counts[i], counts[i]) for i in range(len(vehicles)) if counts[i] >= need]
            few = [vehicles[i] for i in range(len(vehicles)) if counts[i] < need]
            link, how = self._link("tiers"), "Each vehicle's record compared with the fastest vehicle's, averaged over the tracks where it has a time."
        else:
            t = _find(tracks, a[1], "track")
            title = tracks[t - 1]
            g = gaps(t)
            rows = [(i, g[i], 1) for i in range(len(vehicles)) if g[i] is not None]
            few = [vehicles[i] for i in range(len(vehicles)) if g[i] is None]
            link, how = self._link("tiers"), "Each vehicle's record on this track compared with the fastest vehicle's."
        if not rows:
            return ["**%s — vehicle tier list** (%s): there aren't enough times yet." % (title, what)]
        rows.sort(key=lambda r: r[1])
        lines = []
        for k, nm in enumerate(names):
            lo = cuts[k - 1] if k else None
            hi = cuts[k] if k < len(cuts) else None
            band = ("up to +%g%%" % hi) if k == 0 else ("over +%g%%" % lo) if hi is None else "+%g%% to +%g%%" % (lo, hi)
            members = [r for r in rows if (r[1] * 100 <= hi if hi is not None else True) and (r[1] * 100 > lo if lo is not None else True)]
            if not members:
                lines.append("**%s** (%s): -" % (nm, band))
                continue
            lines.append("**%s** (%s): %s" % (nm, band, ", ".join("%s +%.1f%%%s" % (
                vehicles[i], g * 100, " (%d tracks)" % n if t == 0 and n < len(tracks) and race else "") for i, g, n in members)))
        head = "**%s · vehicle tier list** — based on %s\n" % (title, what)
        foot = "\n_%s Tiers: S is the fastest.%s_\n%s" % (how, (" Too few times: %s." % ", ".join(few)) if few else "", link)
        return _chunks(lines, head, foot)

    # ---- /leaderboard ----
    def _top(self, a, core, added):
        tracks, vehicles = core["tracks"], core["vehicles"]
        mode = a[0].lower()
        size = int(a[-1]) if a[-1].isdigit() else 10
        t = _find(tracks, a[1], "track")
        tn = tracks[t - 1]
        if mode == "ta":
            if a[2].lower() == ANY:
                board = self.site.track_board_vehicles(t, added)
                return _board_messages(tn + " · any vehicle", board, size, self._link("tracks/%d" % t), vehicles=True,
                                       note="_Each driver's best time in any vehicle._")
            v = _find(vehicles, a[2], "vehicle")
            return _board_messages("%s · %s" % (tn, vehicles[v - 1]), self.site.board(t, v, added), size,
                                   self._link("tracks/%d/%d" % (t, v)))
        if mode == "hardcore":
            return _board_messages(tn + " · Hardcore", self.site.hardcore_board(t, added), size,
                                   self._link("hardcore/%d" % t))
        if mode == "race":
            on, pk = a[3].upper()[:1], a[4].upper()[:1]
            label = "3 laps · %s · %s" % ("Online" if on == "Y" else "Offline", "with perks" if pk == "Y" else "no perks")
            link = self._link("races/%d/%s%s" % (t, on, pk))
            if a[2].lower() == ANY:
                board = self.site.race_board(t, on, pk, added)
                veh = self._race_vehicles(t, on, pk, added)
                rows = [(n, c, veh.get((n.lower(), c), "")) for n, c in board]
                return _board_messages("%s · %s" % (tn, label), rows, size, link, vehicles=True,
                                       note="_Each driver's best 3-lap time in any vehicle._")
            if (on, pk) != ("Y", "Y"):
                raise QueryError("Boards for one vehicle are only kept for 3-lap races that are online with perks. "
                                 "Leave the vehicle out to see the board for any vehicle.")
            v = _find(vehicles, a[2], "vehicle")
            return _board_messages("%s · %s · %s" % (tn, vehicles[v - 1], label),
                                   self.site.race_class_board(t, v, added), size, link)
        raise QueryError("I don't know that kind of leaderboard.")

    def _race_vehicles(self, t, on, pk, added):
        core, _ = self.site.data()
        out = {}
        d = core.get("race", {}).get("%s%s_fast_%d" % (on, pk, t))
        from .site import parse_time
        for row in (d["rows"] if d else []):
            cs = parse_time(row[4])
            if cs is not None:
                out[(row[1].lower(), cs)] = row[3]
        vehicles = core["vehicles"]
        for x in added:
            if x.get("kind") == "r" and int(x["track"]) == t and (x.get("online") or "Y") == on and (x.get("perks") or "Y") == pk:
                v = int(x.get("vehicle") or 0)
                if 1 <= v <= len(vehicles):
                    out[(str(x["name"]).lower(), int(x["cs"]))] = vehicles[v - 1]
        return out

    # ---- /records ----
    def _records(self, a, tracks, vehicles, added):
        track, veh = a[0], a[1]
        if track.lower() == ANY and veh.lower() == ANY:
            raise QueryError("Pick a track, a vehicle, or both.")
        lines = []
        if veh.lower() == ANY:                      # every vehicle on one track
            t = _find(tracks, track, "track")
            head = "**%s** — time attack records\n" % tracks[t - 1]
            recs = []
            for v in range(1, len(vehicles) + 1):
                b = self.site.board(t, v, added)
                if b:
                    recs.append((vehicles[v - 1], b[0][0], b[0][1]))
            fastest = min((r[2] for r in recs), default=None)
            for vn, n, c in recs:
                lines.append("%-14s %9s  %s%s" % (vn, fmt_cs(c), _short(n, 22), "  🏆" if c == fastest else ""))
            extra = ["", "3 laps (online, with perks, any vehicle):"]
            rb = self.site.race_records(t, "Y", "Y", "", added)[0]
            extra.append("%-14s %9s  %s" % (rb[2] or "", fmt_cs(rb[1]), _short(rb[0], 22)) if rb else "no times yet")
            hb = self.site.hardcore_board(t, added)
            extra += ["", "Hardcore:", "%-14s %9s  %s" % ("", fmt_cs(hb[0][1]), _short(hb[0][0], 22)) if hb else "no times yet"]
            body = "```\n" + "\n".join(lines + extra) + "\n```"
            return _chunks([body], head, self._link("tracks/%d" % t))
        v = _find(vehicles, veh, "vehicle")
        if track.lower() == ANY:                    # one vehicle on every track
            head = "**%s** — time attack records on every track\n" % vehicles[v - 1]
            recs = []
            for t in range(1, len(tracks) + 1):
                b = self.site.board(t, v, added)
                recs.append("%-22s %9s  %s" % (_short(tracks[t - 1], 22), fmt_cs(b[0][1]) if b else "-",
                                                _short(b[0][0], 18) if b else ""))
            blocks = ["```\n" + "\n".join(recs[i:i + 18]) + "\n```" for i in range(0, len(recs), 18)]
            return _chunks(blocks, head)
        t = _find(tracks, track, "track")             # one track, one vehicle
        head = "**%s · %s**\n" % (tracks[t - 1], vehicles[v - 1])
        b = self.site.board(t, v, added)
        out = ["Time attack record: %s by **%s**" % (fmt_cs(b[0][1]), b[0][0]) if b else "Time attack: no times yet"]
        rc = self.site.race_class_board(t, v, added)
        out.append("3-lap record (online, with perks): %s by **%s**" % (fmt_cs(rc[0][1]), rc[0][0]) if rc
                   else "3-lap record (online, with perks): no times yet")
        return _chunks(out, head, "\n" + self._link("tracks/%d/%d" % (t, v)))

    # ---- /empty ----
    def _empty(self, a, tracks, vehicles, added):
        on, pk = a[0].upper()[:1], a[1].upper()[:1]
        label = "%s, %s" % ("online" if on == "Y" else "offline", "with perks" if pk == "Y" else "no perks")
        wanted = range(1, len(tracks) + 1) if a[2].lower() == ANY else [_find(tracks, a[2], "track")]
        lines, empty_total, combos = [], 0, 0
        for t in wanted:
            have = self.site.race_vehicle_names(t, on, pk, added)
            missing = [v for v in vehicles if v not in have]
            combos += len(vehicles)
            empty_total += len(missing)
            if not missing:
                continue
            if not have:
                lines.append("**%s**: no 3-lap times at all" % tracks[t - 1])
            else:
                lines.append("**%s** (%d empty): %s" % (tracks[t - 1], len(missing), ", ".join(missing)))
        head = "**Empty 3-lap leaderboards** (%s): %d of %d track and vehicle combinations have no time yet\n\n" % (
            label, empty_total, combos)
        note = ""
        if (on, pk) != ("Y", "Y"):
            note = ("\n_For this mode only each driver's best time is kept, so a vehicle can show as empty here "
                    "and still have slower times from drivers who did better in another vehicle._")
        if not lines:
            return [head.rstrip() + "\nEvery one of them has a time." + note]
        return _chunks(lines, head, note)

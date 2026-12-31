"""Reads the leaderboard data published on the site and the shared list of added times,
and writes new added times to the same shared list the site's Add Time tab uses."""
import json
import os
import time
import uuid

import requests

CAP_CS = 59999  # the site hides these placeholder times too
CACHE_SECONDS = 1800


class Site:
    def __init__(self, cfg):
        self.cfg = cfg
        self._core = None
        self._boards = None
        self._at = 0

    # ---- site data (core.json, boards.json) ----
    def _get_json(self, name):
        base = self.cfg.site_url
        if base.startswith("http"):
            r = requests.get(base + "/" + name, timeout=30, headers={"User-Agent": "route666-discord-bot"})
            r.raise_for_status()
            return r.json()
        with open(os.path.join(base, name), encoding="utf-8") as f:  # a local folder, used by the tests
            return json.load(f)

    def data(self):
        if self._core is None or time.time() - self._at > CACHE_SECONDS:
            try:
                core, boards = self._get_json("core.json"), self._get_json("boards.json")
                self._core, self._boards, self._at = core, boards, time.time()
            except Exception:
                if self._core is None:
                    raise
        return self._core, self._boards

    def race_vehicle(self):
        """race_vehicle.json: every driver's best 3-lap time per track and vehicle (online, with perks only)."""
        if getattr(self, "_rv", None) is None or time.time() - getattr(self, "_rvat", 0) > CACHE_SECONDS:
            try:
                self._rv, self._rvat = self._get_json("race_vehicle.json"), time.time()
            except Exception:
                if getattr(self, "_rv", None) is None:
                    self._rv = {"n": [], "b": {}}
        return self._rv

    # ---- shared added times (Supabase) ----
    def _headers(self, extra=None):
        h = {"apikey": self.cfg.supabase_key, "Content-Type": "application/json"}
        if self.cfg.supabase_key.startswith("eyJ"):
            h["Authorization"] = "Bearer " + self.cfg.supabase_key
        h.update(extra or {})
        return h

    def added_times(self):
        url = (self.cfg.supabase_url + "/rest/v1/added_times"
               "?select=name,track,vehicle,cs,kind,online,perks&limit=5000")
        r = requests.get(url, headers=self._headers(), timeout=30)
        r.raise_for_status()
        return r.json()

    def post_time(self, name, track, vehicle, cs, kind="ta", on=None, pk=None):
        body = {"id": str(uuid.uuid4()), "kind": kind, "name": name, "track": track, "vehicle": vehicle, "cs": cs}
        if kind == "r":
            body["online"], body["perks"] = on, pk
        r = requests.post(self.cfg.supabase_url + "/rest/v1/added_times",
                          headers=self._headers({"Prefer": "return=minimal"}), data=json.dumps(body), timeout=30)
        if r.status_code in (200, 201, 204, 409):
            return True
        raise RuntimeError("the database refused it (%s)" % r.status_code)

    def delete_time(self, name, track, vehicle, cs, kind="ta", on=None, pk=None):
        """Removes the newest matching added time through a database function that checks a secret phrase.
        Returns how many rows were removed (0 or 1)."""
        body = {"p_secret": self.cfg.delete_secret, "p_name": name, "p_track": track, "p_vehicle": vehicle,
                "p_cs": cs, "p_kind": kind, "p_online": on if kind == "r" else None,
                "p_perks": pk if kind == "r" else None}
        r = requests.post(self.cfg.supabase_url + "/rest/v1/rpc/delete_added_time",
                          headers=self._headers(), data=json.dumps(body), timeout=30)
        if r.status_code != 200:
            raise RuntimeError("the database refused it (%s)" % r.status_code)
        try:
            return int(r.json())
        except Exception:
            return 0

    # ---- merged board for one track and vehicle ----
    def board(self, track, vehicle, added=None):
        """Every driver's best time on this track in this vehicle class, fastest first.
        Joban's data plus the times added on the site. Returns [(name, cs)]."""
        core, boards = self.data()
        names = core["names"]
        best = {}
        for r in boards["classBoards"].get("%d_%d" % (track, vehicle), []):
            if r[1] == CAP_CS:
                continue
            best[names[r[0]].lower()] = (names[r[0]], r[1])
        ref = min((v[1] for v in best.values()), default=0)
        for a in (added if added is not None else self.added_times()):
            if a.get("kind", "ta") != "ta":
                continue
            if int(a["track"]) != track or int(a["vehicle"]) != vehicle or a["cs"] == CAP_CS or too_fast(a["cs"], ref, 2500):
                continue
            k = str(a["name"]).lower()
            if k not in best or a["cs"] < best[k][1]:
                best[k] = (str(a["name"]), int(a["cs"]))
        return sorted(best.values(), key=lambda x: x[1])

    def overall(self, track, added=None):
        """Best time per driver on a track in any vehicle."""
        core, boards = self.data()
        names = core["names"]
        best = {}
        for r in boards["trackBoards"].get(str(track), []):
            if r[2] == CAP_CS:
                continue
            best[names[r[0]].lower()] = (names[r[0]], r[2])
        ref = min((v[1] for v in best.values()), default=0)
        for a in (added if added is not None else self.added_times()):
            if a.get("kind", "ta") != "ta":
                continue
            if int(a["track"]) != track or a["cs"] == CAP_CS or too_fast(a["cs"], ref, 2500):
                continue
            k = str(a["name"]).lower()
            if k not in best or a["cs"] < best[k][1]:
                best[k] = (str(a["name"]), int(a["cs"]))
        return sorted(best.values(), key=lambda x: x[1])

    # ---- 3-lap race board for one track and mode (best time per driver, any vehicle) ----
    def race_board(self, track, on, pk, added=None):
        core, _ = self.data()
        d = core.get("race", {}).get("%s%s_fast_%d" % (on, pk, track))
        best = {}
        for row in (d["rows"] if d else []):
            cs = parse_time(row[4])
            if cs is None or cs == CAP_CS:
                continue
            k = row[1].lower()
            if k not in best or cs < best[k][1]:
                best[k] = (row[1], cs)
        best = {k: v for k, v in best.items() if v in drop_glitches(best.values())}
        ref = min((v[1] for v in best.values()), default=0)
        for a in (added if added is not None else self.added_times()):
            if a.get("kind") != "r" or int(a["track"]) != track:
                continue
            if (a.get("online") or "Y") != on or (a.get("perks") or "Y") != pk or a["cs"] == CAP_CS or too_fast(a["cs"], ref, 9000):
                continue
            k = str(a["name"]).lower()
            if k not in best or a["cs"] < best[k][1]:
                best[k] = (str(a["name"]), int(a["cs"]))
        return sorted(best.values(), key=lambda x: x[1])


    def race_records(self, track, on, pk, vehicle_name, added=None):
        """The fastest 3-lap time on this board in any vehicle, and the fastest in this vehicle class.
        Each is (name, cs, vehicle_name) or None."""
        core, _ = self.data()
        rows = []
        d = core.get("race", {}).get("%s%s_fast_%d" % (on, pk, track))
        for row in (d["rows"] if d else []):
            cs = parse_time(row[4])
            if cs is not None and cs != CAP_CS:
                rows.append((row[1], cs, row[3]))
        rows = drop_glitches(rows)
        ref = min((r[1] for r in rows), default=0)
        vehicles = core["vehicles"]
        for a in (added if added is not None else self.added_times()):
            if a.get("kind") != "r" or int(a["track"]) != track or a["cs"] == CAP_CS or too_fast(a["cs"], ref, 9000):
                continue
            if (a.get("online") or "Y") != on or (a.get("perks") or "Y") != pk:
                continue
            v = int(a.get("vehicle") or 0)
            rows.append((str(a["name"]), int(a["cs"]), vehicles[v - 1] if 1 <= v <= len(vehicles) else ""))
        best = min(rows, key=lambda r: r[1]) if rows else None
        cls = [r for r in rows if r[2] == vehicle_name]
        return best, (min(cls, key=lambda r: r[1]) if cls else None)

    # ---- hardcore board for one track (best time per driver) ----
    def hardcore_board(self, track, added=None):
        core, _ = self.data()
        names = core["names"]
        best = {}
        for r in core.get("hardcoreTracks", {}).get(str(track), []):
            if r[2] == CAP_CS:
                continue
            n = names[r[1]] if isinstance(r[1], int) else str(r[1])
            best[n.lower()] = (n, r[2])
        ref = min((v[1] for v in best.values()), default=0)
        for a in (added if added is not None else self.added_times()):
            if a.get("kind") != "h" or int(a["track"]) != track or a["cs"] == CAP_CS or too_fast(a["cs"], ref, 2500):
                continue
            k = str(a["name"]).lower()
            if k not in best or a["cs"] < best[k][1]:
                best[k] = (str(a["name"]), int(a["cs"]))
        return sorted(best.values(), key=lambda x: x[1])

    # ---- boards for the /leaderboard, /records and /empty commands ----
    def race_class_board(self, track, vehicle, added=None):
        """3-lap times, online with perks, in one vehicle class: [(name, cs)] fastest first."""
        core, _ = self.data()
        rv = self.race_vehicle()
        best = {}
        for r in rv["b"].get("%d_%d" % (track, vehicle), []):
            if r[1] == CAP_CS:
                continue
            n = rv["n"][r[0]]
            best[n.lower()] = (n, r[1])
        glitch = set(self.race_hidden(track))
        best = {k: v for k, v in best.items() if (v[0].lower(), v[1]) not in glitch}
        ref = min((v[1] for v in best.values()), default=0)
        for a in (added if added is not None else self.added_times()):
            if a.get("kind") != "r" or int(a["track"]) != track or int(a["vehicle"]) != vehicle:
                continue
            if (a.get("online") or "Y") != "Y" or (a.get("perks") or "Y") != "Y" or a["cs"] == CAP_CS or too_fast(a["cs"], ref, 9000):
                continue
            k = str(a["name"]).lower()
            if k not in best or a["cs"] < best[k][1]:
                best[k] = (str(a["name"]), int(a["cs"]))
        return sorted(best.values(), key=lambda x: x[1])

    def race_hidden(self, track):
        """(name_lower, cs) of Joban's online-with-perks 3-lap rows hidden as glitches on this track."""
        core, _ = self.data()
        d = core.get("race", {}).get("YY_fast_%d" % track)
        rows = []
        for row in (d["rows"] if d else []):
            cs = parse_time(row[4])
            if cs is not None and cs != CAP_CS:
                rows.append((row[1].lower(), cs))
        kept = drop_glitches(rows)
        return [r for r in rows if r not in kept]

    def track_board_vehicles(self, track, added=None):
        """Best time per driver on a track in any vehicle, with the vehicle: [(name, cs, vehicle_name)]."""
        core, _ = self.data()
        best = {}
        for v in range(1, len(core["vehicles"]) + 1):
            for n, c in self.board(track, v, added):
                if n.lower() not in best or c < best[n.lower()][1]:
                    best[n.lower()] = (n, c, core["vehicles"][v - 1])
        return sorted(best.values(), key=lambda x: x[1])

    def race_vehicle_names(self, track, on, pk, added=None):
        """Vehicle names that have a 3-lap time on this board. Exact for online with perks; for the other modes
        only each driver's best is known, so a class can be missing here and still have slower times."""
        core, _ = self.data()
        if on == "Y" and pk == "Y":
            return {core["vehicles"][v - 1] for v in range(1, len(core["vehicles"]) + 1)
                    if self.race_class_board(track, v, added)}
        d = core.get("race", {}).get("%s%s_fast_%d" % (on, pk, track))
        have = {row[3] for row in (d["rows"] if d else [])}
        vehicles = core["vehicles"]
        for a in (added if added is not None else self.added_times()):
            if a.get("kind") == "r" and int(a["track"]) == track and (a.get("online") or "Y") == on and (a.get("perks") or "Y") == pk:
                v = int(a.get("vehicle") or 0)
                if 1 <= v <= len(vehicles):
                    have.add(vehicles[v - 1])
        return have


def too_fast(cs, ref, floor):
    """A time added here is hidden when it is more than 20% faster than the board's best, or under a floor."""
    return cs < floor or (ref and cs < ref * 0.8)


def drop_glitches(rows):
    """rows: [(name, cs, ...)]. Joban's 3-lap rows whose time is under half of the next driver's are glitches."""
    rows = list(rows)
    for _ in range(5):
        cs = sorted(r[1] for r in rows)
        if len(cs) < 2 or not cs[0] < cs[1] * 0.5:
            break
        rows = [r for r in rows if r[1] != cs[0]]
    return rows


def parse_time(t):
    """'2:51.69' -> 17169. None if it isn't a time."""
    import re
    m = re.match(r"^\s*(\d+):(\d{2})\.(\d{2})\s*$", str(t))
    return int(m[1]) * 6000 + int(m[2]) * 100 + int(m[3]) if m else None

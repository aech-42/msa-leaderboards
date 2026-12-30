"""Reads the caption that comes with a screenshot: driver name, track, vehicle and time.

The bot never guesses. If anything is missing or could mean two things, it raises
ParseError and the bot asks the person to post again.
"""
import re

USAGE = ("Post the screenshot with a caption like `YourName | Track | Vehicle | 0:52.43` (under a minute you can write just `52.43`). "
         "For a 3-lap race add `race`, `online` or `offline`, and `perks` or `no perks`, "
         "like `YourName | Track | Vehicle | 2:51.69 | race | online | perks`. "
         "For a hardcore time add `hardcore` (no vehicle needed): `YourName | Track | hardcore | 2:29.93`")
RACE_USAGE = ("For a 3-lap race time I also need to know if it was Online or Offline, and With perks or No perks. "
              "Add them to the caption, like `YourName | Track | Vehicle | 2:51.69 | race | online | perks`.")

TIME_RE = re.compile(r"(?<![\d:.])(\d{1,3}):([0-5]\d)[.,:](\d{2})(?!\d)")
# a time under a minute can be written without the leading 0:, like 32.48 (the fastest allowed is 0:30.00)
SHORT_RE = re.compile(r"(?<![\d:.])([3-5]\d)[.,](\d{2})(?!\d)")
MIN_CS, MAX_CS, CAP_CS = 3000, 360000, 59999

# Nicknames, short forms and the usual misspellings for tracks. Only used when the full track name isn't in the
# message, so a driver called "Smoke" posting on Baked is not confused. Left out on purpose: words that would match
# two tracks ("bridge", "end", "high", "war").
TRACK_ALIASES = {
    "Welcome to the Neighbourhood": ["neighbourhood", "neighborhood", "neighbourhod", "welcome", "wttn", "neighbour"],
    "Bridge to Nowhere": ["nowhere", "btn", "bridge to no where"],
    "Off the Rails": ["rails", "otr", "off rails"],
    "City Limits": ["city", "limits", "citylimit"],
    "Dock of the Bay": ["dock", "docks", "dotb", "cock of the bay", "dock of bay"],
    "Baked": ["bake"],
    "Maul Rats": ["maul", "rats", "mall rats", "mall rat", "maulrat"],
    "Aces High": ["aces", "ace high"],
    "Buena Vista": ["buena", "vista"],
    "Rubbernecking": ["rubber", "rubber necking", "rubbernecker", "rubbernecking"],
    "Credit Crunch": ["credit", "crunch"],
    "Rising Damp": ["rising", "damp"],
    "Mile High Club": ["mile", "mhc", "mile high"],
    "Road Warriors": ["road", "warriors", "warrior", "road warrior"],
    "Pier Pressure": ["pier", "pier pressue"],
    "Ship Shape": ["ship", "shit shape", "shipshape"],
    "Wargames": ["war games", "wargame", "war game"],
    "Waves of Mutilation": ["waves", "mutilation", "wom", "wave of mutilation", "waves of mutilatin"],
    "Suburban Shakedown": ["suburban", "shakedown", "subhuman shitclown", "subhuman", "shitclown", "sub shakedown"],
    "Terminal Velocity": ["terminal", "velocity"],
    "Retail Therapy": ["retail", "retail theropy", "retail therapy", "therapy", "theropy"],
    "End of the Line": ["eotl", "end of line", "the line"],
    "A Bridge Too Far": ["bridge too far", "btf", "bridge 2 far", "too far"],
    "Up in Smoke": ["smoke", "uis", "up n smoke"],
    "The End is Nigh": ["nigh", "end is nigh", "the end is near", "teein"],
    "Financial Ruin": ["financial", "ruin", "finacial ruin"],
    "High Way": ["highway", "hiway"],
    "Car Go": ["cargo", "car go"],
    "Double-Decker": ["double decker", "decker", "doubledecker", "double deck"],
    "Sea Spray": ["spray", "seaspray"],
    "Coach Party": ["coach", "coachparty"],
    "Mainlining": ["mainline", "main lining", "main line"],
    "Falling Down": ["falling", "fall down"],
    "Jailhouse Rock": ["jailhouse", "jail house", "jail", "jhr"],
    "Lunatics Unite": ["lunatics", "lunatic", "lunatic unite"],
}

VEHICLE_ALIASES = {
    "dirtbike": "Dirt Bike", "bike": None, "superbike": "Superbike", "mudplugger": "Mudplugger",
    "rally": "Rally Car", "muscle": "Muscle Car", "supercar": "Super Car", "monster": "Monster Truck",
    "bigrig": "Big Rig", "racingtruck": "Racing Truck", "supermini": "Supermini",
    "rig": "Big Rig", "plugger": "Mudplugger", "mud": "Mudplugger", "mt": "Monster Truck", "truck": None,
    "rc": "Racing Truck", "sb": "Superbike", "db": "Dirt Bike", "mini": "Supermini", "quad": "ATV",
    "choppa": "Chopper", "muscles": "Muscle Car", "rallycar": "Rally Car", "musclecar": "Muscle Car",
    "monstertruck": "Monster Truck", "dirt": "Dirt Bike",
}


class ParseError(Exception):
    pass


class Incomplete(ParseError):
    """The post is just missing information (no caption, or only some of it). The bot stays silent
    for these, because it can't tell a half-finished time post from an ordinary picture."""


def _key(s):
    return re.sub(r"[^a-z0-9]", "", s.lower())


def _phrase_keys(name):
    keys = {_key(name)}
    low = name.lower()
    for art in ("the ", "a "):
        if low.startswith(art):
            keys.add(_key(low[len(art):]))
    return keys


def _candidates(tokens, table, kind):
    """table: list of (index, [keys]). Returns [(start, end, kind, index)] over token spans."""
    keyed = {}
    for idx, keys in table:
        for k in keys:
            keyed.setdefault(k, set()).add(idx)
    out = []
    n = len(tokens)
    for i in range(n):
        if tokens[i][1] is None:
            continue
        joined = ""
        for j in range(i, min(n, i + 6)):
            if tokens[j][1] is None:  # a separator ends the phrase
                break
            joined += tokens[j][1]
            if joined in keyed:
                for idx in keyed[joined]:
                    out.append((i, j + 1, kind, idx))
    return out


def parse_caption(text, tracks, vehicles):
    text = (text or "").replace("\u2019", "'")
    if not TIME_RE.search(text):
        text = SHORT_RE.sub(lambda m: "0:%s.%s" % (m[1], m[2]), text)
    found = set(TIME_RE.findall(text))
    if not found:
        raise Incomplete("I can't see a time in your message. " + USAGE)
    if len(found) > 1:
        raise ParseError("I can see more than one time in your message. Post one time per screenshot.")
    m, s, c = next(iter(found))
    cs = (int(m) * 60 + int(s)) * 100 + int(c)
    if cs == CAP_CS:
        raise ParseError("9:59.99 is a placeholder time, so I can't add it.")
    if cs < MIN_CS or cs > MAX_CS:
        raise ParseError("That time looks out of range (between 0:30.00 and 60:00.00).")

    rest = TIME_RE.sub(" | ", text)
    # "babes of mutilation", "babes of multiplication", "babes of anything" and plain "babes" all mean Waves of Mutilation
    if "Waves of Mutilation" in tracks:
        rest = re.sub(r"\bbabes?\b(\s+of\s+\w+)?", "Waves of Mutilation", rest, flags=re.I)
    rest = re.sub(r"(^|[|;,\n])\s*(my\s+)?(driver\s+name|name|driver|psn|gamertag|username)\s*(is\s+|:|=)\s*", r"\1 ", rest, flags=re.I)
    raw = re.findall(r"[^\s|;,]+|[|;,]", rest)
    tokens = []  # (original, key or None for separators)
    for t in raw:
        if t in "|;,":
            tokens.append((t, None))
        else:
            tokens.append((t, _key(t)))

    veh_table = []
    for i, n in enumerate(vehicles):
        keys = {_key(n)}
        veh_table.append((i, keys))
    for alias, target in VEHICLE_ALIASES.items():
        if target in vehicles:
            veh_table[vehicles.index(target)][1].add(alias)

    def pick(use_aliases):
        track_table = [(i, _phrase_keys(n)) for i, n in enumerate(tracks)]
        if use_aliases:
            for i, n in enumerate(tracks):
                for alias in TRACK_ALIASES.get(n, []):
                    track_table[i][1].add(_key(alias))
        cands = _candidates(tokens, track_table, "track") + _candidates(tokens, veh_table, "vehicle")
        cands.sort(key=lambda c: (-(c[1] - c[0]), c[0]))
        chosen, used = [], set()
        for st, en, kind, idx in cands:
            span = set(range(st, en))
            if span & used:
                same_len = [c for c in chosen if set(range(c[0], c[1])) & span and (c[1] - c[0]) == (en - st)]
                if same_len and (kind, idx) != (same_len[0][2], same_len[0][3]):
                    raise ParseError("I can't tell which track and vehicle you mean. " + USAGE)
                continue
            chosen.append((st, en, kind, idx))
            used |= span
        return chosen, used

    chosen, used = pick(False)
    if not {c[3] for c in chosen if c[2] == "track"}:
        chosen, used = pick(True)  # no full track name in the message: try nicknames and misspellings
    t_hits = {c[3] for c in chosen if c[2] == "track"}
    v_hits = {c[3] for c in chosen if c[2] == "vehicle"}
    if not t_hits:
        raise Incomplete("I can't see which track you mean. Write the track name in full. " + USAGE)
    if len(t_hits) > 1:
        raise ParseError("I can see more than one track in your message. One screenshot per post.")
    hc = False
    for i, (orig, key) in enumerate(tokens):
        if i not in used and key in ("hardcore", "hc"):
            hc = True
            used.add(i)
    if not v_hits and not hc:
        raise Incomplete("I can't see which vehicle you mean. " + USAGE)
    if len(v_hits) > 1:
        raise ParseError("I can see more than one vehicle in your message. One screenshot per post.")

    # 3-lap race words: race / 3 laps, online / offline, perks / no perks
    race, on, pk = False, None, None
    n_tok = len(tokens)
    for i, (orig, key) in enumerate(tokens):
        if i in used or key is None:
            continue
        nxt = tokens[i + 1][1] if i + 1 < n_tok else None
        prv = tokens[i - 1][1] if i > 0 and (i - 1) not in used else None
        if key in ("race", "races", "3lap", "3laps", "laps", "lap", "3lapsrace"):
            race = True
            used.add(i)
        elif key == "3" and nxt in ("lap", "laps"):
            race = True
            used |= {i, i + 1}
        elif key == "online":
            on = "Y"
            used.add(i)
        elif key == "offline":
            on = "N"
            used.add(i)
        elif key in ("noperks", "withoutperks"):
            pk = "N"
            used.add(i)
        elif key in ("withperks",):
            pk = "Y"
            used.add(i)
        elif key in ("perks", "perk"):
            if prv in ("no", "without"):
                pk = "N"
                used |= {i, i - 1}
            elif nxt in ("on", "yes", "enabled", "off", "no", "disabled") and (i + 1) not in used:
                pk = "Y" if nxt in ("on", "yes", "enabled") else "N"  # "perks on", "perks off"
                used |= {i, i + 1}
            else:
                pk = "Y"
                used.add(i)
                if prv == "with":
                    used.add(i - 1)
    is_race = race or on is not None or pk is not None
    if hc and is_race:
        raise ParseError("Hardcore times and 3-lap race times are separate. Post one type per screenshot.")
    assumed = is_race and (on is None or pk is None)
    if is_race:
        on = on or "Y"  # not said: online, with perks (the main 3-lap boards)
        pk = pk or "Y"

    left = []
    for i, (orig, key) in enumerate(tokens):
        if i in used:
            left.append(None)  # consumed, acts like a break
        elif key is None:
            left.append(None)
        elif key in ("name", "driver", "psn", "gamertag", "user", "username") and orig.endswith(":"):
            left.append(None)
        else:
            left.append(orig)
    groups, cur = [], []
    for x in left:
        if x is None:
            if cur:
                groups.append(cur)
                cur = []
        else:
            cur.append(x)
    if cur:
        groups.append(cur)
    # words next to each other that were only split by the track/vehicle words belong to separate groups
    # (so "Alice Welcome to the Neighbourhood Rally Car 0:52.43" gives the name "Alice").
    names = [" ".join(g).strip("-:=–—") for g in groups]
    names = [n for n in names if n]
    if not names:
        raise Incomplete("I need your driver name too. " + USAGE)
    if len(names) > 1:
        raise ParseError("I found more than one possible driver name (" + " / ".join(names[:3]) +
                         "). Put the name first, then a | , like `Name | Track | Vehicle | 0:52.43`.")
    name = names[0]
    low = name.lower()
    if len(name) < 2 or len(name) > 40 or "http" in low or "<@" in name or "@everyone" in low or "@here" in low:
        raise ParseError("That driver name isn't valid (2 to 40 characters, no links or mentions).")
    ti = next(iter(t_hits))
    vi = next(iter(v_hits)) if v_hits else 0
    out = {"name": name, "track": ti + 1, "vehicle": vi + 1, "cs": cs,
           "kind": "r" if is_race else "h" if hc else "ta",
           "track_name": tracks[ti], "vehicle_name": "" if hc else vehicles[vi]}
    if is_race:
        out["on"], out["pk"] = on, pk
        out["assumed"] = assumed
    return out


def fmt_cs(cs):
    return "%d:%02d.%02d" % (cs // 6000, (cs // 100) % 60, cs % 100)

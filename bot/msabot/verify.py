"""Checks a screenshot against what the person typed. The bot never trusts a value it read
by itself: it only confirms that the time they typed really is in the picture, tied to either the
"Vehicle Best" label on the in-game HUD, or to the typed driver name in a results table, with the
track name or the words RACE RESULTS on the same screen."""
import io
import re
from dataclasses import dataclass, field

from PIL import Image, ImageOps

try:
    import pytesseract
    from pytesseract import Output
except Exception:  # pragma: no cover
    pytesseract = None
try:
    from rapidfuzz import fuzz
except Exception:  # pragma: no cover
    fuzz = None

Image.MAX_IMAGE_PIXELS = 60_000_000
# The game's font often loses the dot (or even the colon) when it is read, so both are optional.
LOOSE_TIME = re.compile(r"(?<!\d)(\d{1,3})\s*[:;]?\s*(\d{2})\s*[.,:;]?\s*(\d{2})(?!\d)")
PLACEHOLDER = re.compile(r"disqualif|dnf|no\s*time\s*set|retired|did\s*not", re.I)


# The computer-controlled drivers on a single-player Hardcore results screen. The player is always
# Mash, Tyler or Big Dog. Online and offline 3-lap races never list these names.
NPC_NAMES = ["Howitzer", "Flameboy", "Eight-Bit", "Lucky", "Vigilante", "Chronic", "Big Blue", "Memphis Red",
             "Dynamo", "Piper", "Kookaburra", "Casket Dan", "Ratfood", "Bueno"]
from .verify_consts import NPC_MIN  # noqa: E402


def npc_count(text):
    nt = _norm(text)
    n = 0
    for name in NPC_NAMES:
        k = _norm(name)
        if k in nt or (fuzz is not None and len(k) >= 8 and fuzz.partial_ratio(k, nt) >= 90):
            n += 1
    return n


@dataclass
class VerifyResult:
    ok: bool
    time_found: bool = False
    context_found: bool = False   # track name, or RACE RESULTS for a race
    tied: bool = False            # time tied to the typed name, or to Vehicle Best
    how: str = ""
    npcs: int = 0                 # how many Hardcore opponent names were read on the screen
    notes: list = field(default_factory=list)


def times_in(text):
    return {(int(m) * 60 + int(s)) * 100 + int(c) for m, s, c in LOOSE_TIME.findall(text)}


def _norm(s):
    return re.sub(r"[^a-z0-9]", "", s.lower())


def has_phrase(text, phrase, threshold):
    nt, npz = _norm(text), _norm(phrase)
    if len(npz) < 3:
        return False
    if npz in nt:
        return True
    if fuzz is None or len(npz) < 5:
        return False
    return fuzz.partial_ratio(npz, nt) >= threshold


class Phrase:
    __slots__ = ("text", "l", "t", "r", "b")

    def __init__(self, w):
        self.text, self.l, self.t, self.r, self.b = w["text"], w["l"], w["t"], w["l"] + w["w"], w["t"] + w["h"]

    @property
    def cy(self):
        return (self.t + self.b) / 2

    @property
    def h(self):
        return self.b - self.t

    def add(self, w):
        self.text += " " + w["text"]
        self.r = max(self.r, w["l"] + w["w"])
        self.t, self.b = min(self.t, w["t"]), max(self.b, w["t"] + w["h"])


def phrases(words):
    """Joins neighbouring words on the same row into phrases ("[The]" + "NPCtopic")."""
    out = []
    for w in sorted(words, key=lambda x: x["l"]):
        h = w["h"]
        best = None
        for p in out:
            gap = w["l"] - p.r
            if -h * 0.3 <= gap <= h * 1.3 and abs((w["t"] + h / 2) - p.cy) <= 0.45 * max(h, p.h):
                if best is None or gap < w["l"] - best.r:
                    best = p
        if best:
            best.add(w)
        else:
            out.append(Phrase(w))
    return out


def _alpha(s):
    return sum(c.isalpha() for c in s)


def row_match(ph, cs, name, width):
    """Is the typed time on the same table row as the typed driver name?"""
    T = [p for p in ph if cs in times_in(p.text)]
    if not T:
        return ""
    for p in T:  # name and time in one phrase
        if has_phrase(p.text, name, 90):
            return "same line"
    N = [p for p in ph if has_phrase(p.text, name, 90) and not times_in(p.text)]
    tx = 0.05 * width
    nx = 0.08 * width
    for t in T:
        tcol = sorted((p for p in ph if abs(p.l - t.l) <= tx * 1.6 and (times_in(p.text) or PLACEHOLDER.search(p.text))),
                      key=lambda p: p.cy)
        q = tcol.index(t)
        for n in N:
            ncol = sorted((p for p in ph if abs(p.l - n.l) <= nx and _alpha(p.text) >= 3 and not times_in(p.text)
                           and not PLACEHOLDER.search(p.text)), key=lambda p: p.cy)
            if n not in ncol:
                continue
            r = ncol.index(n)
            if len(ncol) == len(tcol):
                if r == q:
                    return "row order"
                continue  # same number of rows, different rows: they are not the same row
            # flat screenshot with a row the reader missed: same height, and each is the other's closest
            pitch = max(t.h, n.h)
            if len(tcol) > 1:
                ys = [p.cy for p in tcol]
                pitch = min(b - a for a, b in zip(ys, ys[1:]))
            overlap = min(n.b, t.b) - max(n.t, t.t)
            if overlap >= 0.8 * min(n.h, t.h) and abs(n.cy - t.cy) <= 0.3 * pitch:
                near_n = min(ncol, key=lambda p: abs(p.cy - t.cy))
                near_t = min(tcol, key=lambda p: abs(p.cy - n.cy))
                if near_n is n and near_t is t:
                    return "same height"
    return ""


def hud_match(ph, cs, width):
    """The time right under the words Vehicle Best on the in-game HUD."""
    for lab in ph:
        if not (has_phrase(lab.text, "vehiclebest", 82) or has_phrase(lab.text, "vehicle best", 82)):
            continue
        if len(_norm(lab.text)) > 22:
            continue
        below = [p for p in ph if times_in(p.text) and p.cy > lab.cy and p.cy - lab.cy <= 4 * max(lab.h, p.h)
                 and abs((p.l + p.r) / 2 - (lab.l + lab.r) / 2) <= 0.2 * width]
        if not below:
            continue
        nxt = min(below, key=lambda p: p.cy - lab.cy)
        if times_in(nxt.text) == {cs} or cs in times_in(nxt.text) and len(times_in(nxt.text)) == 1:
            return True
    return False


def evaluate(words, width, cs, track_name, name, kind):
    """One OCR pass: returns (time_found, context_found, how)."""
    ph = phrases(words)
    text = " ".join(p.text for p in ph)
    tf = cs in times_in(text)
    if kind == "h":  # a Hardcore results screen only says RACE RESULTS at the top
        ctx = has_phrase(text, "race results", 85) or has_phrase(text, track_name, 88)
    elif kind == "rr":  # the RACE RESULTS title itself must be on screen (a track name alone isn't enough)
        ctx = has_phrase(text, "race results", 85)
    elif kind == "r":
        ctx = has_phrase(text, "race results", 85) or has_phrase(text, track_name, 88)
    else:
        ctx = has_phrase(text, track_name, 88)
    how = ""
    if kind == "ta" and hud_match(ph, cs, width):
        how = "Vehicle Best"
    elif tf:
        how = row_match(ph, cs, name, width)
    return tf, ctx, how


def _passes(img):
    g = ImageOps.grayscale(img)
    w, h = g.size
    scale = 1.0
    if w < 2000:
        scale = 2000 / w
    if w * scale > 3200:
        scale = 3200 / w
    if abs(scale - 1) > 0.05:
        g = g.resize((max(1, int(w * scale)), max(1, int(h * scale))), Image.LANCZOS)
    ac = ImageOps.autocontrast(g)
    yield "plain", ac
    yield "inverted", ImageOps.invert(ac)
    yield "bright text", ImageOps.invert(g.point(lambda p: 255 if p > 170 else 0))
    yield "dark text", g.point(lambda p: 0 if p < 90 else 255)


def load_image(data):
    img = Image.open(io.BytesIO(data))
    img.load()
    img = ImageOps.exif_transpose(img)
    if img.mode not in ("RGB", "L"):
        img = img.convert("RGB")
    return img


def _tess(im, psm):
    d = pytesseract.image_to_data(im, config="--psm %d" % psm, output_type=Output.DICT, timeout=60)
    out = []
    for i, t in enumerate(d["text"]):
        t = (t or "").strip()
        try:
            conf = float(d["conf"][i])
        except Exception:
            conf = -1
        if t and conf >= 35:
            out.append({"text": t, "l": d["left"][i], "t": d["top"][i], "w": d["width"][i], "h": d["height"][i]})
    return out


def verify(data, cs, track_name, name, kind="ta", mode="any_name", ocr=None):
    """mode: "any_name" (default: the typed time and the track, or the "race results" title, must be on the screen;
    whose name it is does not matter), "strict" (the time must also be on the typed name's row) or "time_only".
    kind: 'ta' (time attack) or 'r' (3-lap race). ocr: optional function(image, psm) -> words, for tests."""
    res = VerifyResult(False)
    try:
        img = load_image(data)
    except Exception:
        res.notes.append("I couldn't open that image.")
        return res
    if img.size[0] < 400 or img.size[1] < 200:
        res.notes.append("That picture is too small to read.")
        return res
    if ocr is None:
        if pytesseract is None:
            res.notes.append("Text reading isn't installed on the bot.")
            return res
        ocr = _tess

    def done():
        if mode == "time_only":
            return res.time_found
        if mode == "strict":
            return res.time_found and res.tied and (res.how == "Vehicle Best" or res.context_found)
        return res.time_found and (res.context_found or res.how == "Vehicle Best")

    for psm in (6, 11):
        for label, im in _passes(img):
            try:
                words = ocr(im, psm)
            except Exception:
                continue
            tf, ctx, how = evaluate(words, im.size[0], cs, track_name, name, kind)
            res.npcs = max(res.npcs, npc_count(" ".join(w["text"] for w in words)))
            res.time_found |= tf
            res.context_found |= ctx
            if how and not res.tied:
                res.tied, res.how = True, how
            if done():
                res.ok = True
                return res
    res.ok = done()
    return res

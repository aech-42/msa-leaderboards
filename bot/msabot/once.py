"""One pass over the channel: find new screenshot posts, handle each, reply. Run on a schedule."""
import os
import sys
from datetime import datetime, timezone

from .config import Config
from .discord_api import DiscordAPI
from .handler import Handler
from .site import Site

IMAGE_TYPES = ("image/png", "image/jpeg", "image/jpg", "image/webp")
MAX_BYTES = 12 * 1024 * 1024
MAX_AGE = 48 * 3600
DONE = ("✅", "❌", "⚠️", "⏳", "ℹ️")
HELP_WORDS = ("!route666", "!help", "!times")
HELP = ("**Route 666 times bot**\nPost your in-game screenshot with a caption like:\n"
        "`YourName | Track | Vehicle | 0:52.43`\n"
        "I check the time is really in the picture, add it to the Route 666 site, and show where it lands. "
        "If I'm not sure, I don't add anything. I look at the channel every few minutes, so replies are not instant.")


def _ts(m):
    return datetime.fromisoformat(m["timestamp"].replace("Z", "+00:00")).timestamp()


def _handled(m):
    return any(r.get("me") and r["emoji"].get("name") in DONE for r in m.get("reactions", []))


def _images(m):
    return [a for a in m.get("attachments", [])
            if (a.get("content_type") or "").split(";")[0].lower() in IMAGE_TYPES and a.get("size", 0) <= MAX_BYTES]


def pending(messages, now):
    """Messages that need attention, oldest first."""
    out = []
    for m in messages:
        if m.get("author", {}).get("bot") or _handled(m) or now - _ts(m) > MAX_AGE:
            continue
        if _images(m) or (m.get("content", "").strip().lower() in HELP_WORDS):
            out.append(m)
    return sorted(out, key=_ts)


def run(cfg, api, handler, now=None, log=print):
    now = now if now is not None else datetime.now(timezone.utc).timestamp()
    msgs = api.messages(50)
    # posts people made in the last hour that the bot already handled count towards the hourly limit
    for m in msgs:
        if _handled(m) and now - _ts(m) < 3600 and _images(m):
            handler.recent.setdefault(int(m["author"]["id"]), []).append(_ts(m))
    todo = pending(msgs, now)
    done = 0
    for m in todo:
        mid = m["id"]
        if m.get("content", "").strip().lower() in HELP_WORDS and not _images(m):
            api.react(mid, "ℹ️")
            api.reply(mid, HELP)
            continue
        api.react(mid, "⏳")  # claims the message so a later run never handles it twice
        try:
            data = [api.download(a["url"]) for a in _images(m)[:3]]
            reply = handler.handle(int(m["author"]["id"]), m.get("content", ""), data)
            final, text = ("✅" if reply.ok else "❌"), reply.text
        except Exception as e:
            log("error on message %s: %r" % (mid, e))
            final, text = "⚠️", "Something went wrong on my side, so nothing was added. Please try again later."
        try:
            api.react(mid, final)
            api.unreact(mid, "⏳")
        except Exception as e:
            log("reaction failed: %r" % e)
        api.reply(mid, text)
        done += 1
    return done


def main(argv=None):
    argv = argv if argv is not None else sys.argv[1:]
    cfg = Config()
    missing = cfg.missing()
    if missing:
        raise SystemExit("Missing settings: " + ", ".join(missing))
    api = DiscordAPI(cfg.token, cfg.channel_id)
    if "--check" in argv:
        n = len(pending(api.messages(50), datetime.now(timezone.utc).timestamp()))
        print("pending messages:", n)
        out = os.environ.get("GITHUB_OUTPUT")
        if out:
            with open(out, "a") as f:
                f.write("pending=%d\n" % n)
        return
    n = run(cfg, api, Handler(cfg, Site(cfg)))
    print("handled", n, "message(s)")


if __name__ == "__main__":
    main()

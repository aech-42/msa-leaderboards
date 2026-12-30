"""One pass over the channel: find new screenshot posts, handle each, reply. Run on a schedule."""
import os
import sys
from datetime import datetime, timezone

from .config import Config
from .discord_api import DiscordAPI
from .handler import Handler
from .parse import Incomplete, ParseError, parse_caption
from .site import Site

IMAGE_TYPES = ("image/png", "image/jpeg", "image/jpg", "image/webp")
MAX_BYTES = 12 * 1024 * 1024
MAX_AGE = 48 * 3600
DONE = ("✅", "❌", "⚠️", "⏳", "ℹ️")
NUMBERS = ["1️⃣", "2️⃣", "3️⃣", "4️⃣", "5️⃣", "6️⃣", "7️⃣", "8️⃣", "9️⃣", "🔟"]  # reacted for a top ten place
HELP_WORDS = ("!route666", "!help", "!times")
SLASH_PREFIX = "📥 **Add time** — "  # what the Worker puts at the start of an /addtime post
HELP = ("**Route 666 times bot**\nPost your in-game screenshot with a caption like:\n"
        "`YourName | Track | Vehicle | 0:52.43`\n"
        "or use the **/addtime** command, which asks for each thing in turn (`/addtime timeattack`, `race` or `hardcore`).\n"
        "I check the time is really in the picture, add it to the Route 666 site, and show where it lands. "
        "If I'm not sure, I don't add anything. I look at the channel every few minutes, so replies are not instant.")


def _ts(m):
    return datetime.fromisoformat(m["timestamp"].replace("Z", "+00:00")).timestamp()


def _handled(m):
    return any(r.get("me") and r["emoji"].get("name") in DONE for r in m.get("reactions", []))


def _images(m):
    return [a for a in m.get("attachments", [])
            if (a.get("content_type") or "").split(";")[0].lower() in IMAGE_TYPES and a.get("size", 0) <= MAX_BYTES]


def slash(m, bot_id):
    """An /addtime post made by our own Worker: returns (user_id, caption, image_urls) or None.
    Only the bot's own posts count, and the user comes from Discord's record of who ran the command."""
    if not bot_id or str(m.get("author", {}).get("id")) != str(bot_id):
        return None
    content = m.get("content", "")
    if not content.startswith(SLASH_PREFIX):
        return None
    who = (m.get("interaction_metadata") or {}).get("user") or (m.get("interaction") or {}).get("user") or {}
    if not who.get("id"):
        return None
    urls = [(e.get("image") or {}).get("url") for e in m.get("embeds", []) if e.get("image")]
    urls = [u for u in urls if u]
    return int(who["id"]), content[len(SLASH_PREFIX):].split("\n")[0].strip(), urls


def incomplete_check(site):
    """Returns a function(caption) -> True when the caption is only missing information, so the post is
    ignored (no reply, no reaction). If the site data can't be loaded it returns False for everything."""
    try:
        core, _ = site.data()
        tracks, vehicles = core["tracks"], core["vehicles"]
    except Exception:
        return lambda text: False

    def check(text):
        try:
            parse_caption(text, tracks, vehicles)
        except Incomplete:
            return True
        except ParseError:
            return False
        return False
    return check


def pending(messages, now, bot_id=None, incomplete=None):
    """Messages that need attention, oldest first."""
    out = []
    for m in messages:
        if _handled(m) or now - _ts(m) > MAX_AGE:
            continue
        if m.get("author", {}).get("bot"):
            if slash(m, bot_id):
                out.append(m)
            continue
        if m.get("content", "").strip().lower() in HELP_WORDS:
            out.append(m)
        elif _images(m) and not (incomplete and incomplete(m.get("content", ""))):
            out.append(m)
    return sorted(out, key=_ts)


def run(cfg, api, handler, now=None, log=print):
    now = now if now is not None else datetime.now(timezone.utc).timestamp()
    msgs = api.messages(50)
    bot_id = api.me()["id"]
    # posts people made in the last hour that the bot already handled count towards the hourly limit
    for m in msgs:
        if _handled(m) and now - _ts(m) < 3600:
            if _images(m):
                handler.recent.setdefault(int(m["author"]["id"]), []).append(_ts(m))
            elif slash(m, bot_id):
                handler.recent.setdefault(slash(m, bot_id)[0], []).append(_ts(m))
    todo = pending(msgs, now, bot_id, incomplete_check(handler.site))
    done = 0
    for m in todo:
        mid = m["id"]
        sl = slash(m, bot_id)
        if not sl and m.get("content", "").strip().lower() in HELP_WORDS and not _images(m):
            api.react(mid, "ℹ️")
            api.reply(mid, HELP)
            continue
        api.react(mid, "⏳")  # claims the message so a later run never handles it twice
        try:
            if sl:
                uid, caption, urls = sl
                data = [api.download(u) for u in urls[:3]]
            else:
                uid, caption = int(m["author"]["id"]), m.get("content", "")
                data = [api.download(a["url"]) for a in _images(m)[:3]]
            reply = handler.handle(uid, caption, data)
            final, text, rank = ("✅" if reply.ok else "❌"), reply.text, reply.rank
        except Exception as e:
            log("error on message %s: %r" % (mid, e))
            final, text, rank = "⚠️", "Something went wrong on my side, so nothing was added. Please try again later.", None
        try:
            api.react(mid, final)
            api.unreact(mid, "⏳")
            if rank and 1 <= rank <= 10:
                api.react(mid, NUMBERS[rank - 1])
        except Exception as e:
            log("reaction failed: %r" % e)
        if sl:
            api.reply(mid, "<@%d> %s" % (sl[0], text), ping=sl[0])
        else:
            api.reply(mid, text)
        done += 1
    return done


def main(argv=None):
    argv = argv if argv is not None else sys.argv[1:]
    cfg = Config()
    missing = cfg.missing()
    if missing:
        raise SystemExit("Missing settings: " + ", ".join(missing))
    apis = [DiscordAPI(cfg.token, cid) for cid in cfg.channel_ids]
    now = datetime.now(timezone.utc).timestamp()
    check = "--check" in argv
    site = Site(cfg)
    handler = None if check else Handler(cfg, site)
    incomplete = incomplete_check(site) if check else None
    total, failed = 0, 0
    for api in apis:
        try:
            if check:
                total += len(pending(api.messages(50), now, api.me()["id"], incomplete))
            else:
                total += run(cfg, api, handler)
        except Exception as e:
            failed += 1
            # one broken channel (for example the bot was removed from that server) must not stop the others
            print("::warning::Channel %s: %s" % (api.channel, e))
    if check:
        print("pending messages:", total)
        out = os.environ.get("GITHUB_OUTPUT")
        if out:
            with open(out, "a") as f:
                f.write("pending=%d\n" % total)
    else:
        print("handled", total, "message(s)")
    if failed == len(apis):
        raise SystemExit("Could not read any channel. Check the bot is in the server and can see the channel.")


if __name__ == "__main__":
    main()

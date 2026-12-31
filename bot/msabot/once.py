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
QUERY_PREFIX = "🔎 **Leaderboard** — "  # what the Worker puts at the start of /leaderboard, /records and /empty posts
SLASH_PREFIX = "📥 **Add time** — "  # what the Worker puts at the start of an /addtime post
HELP = ("**Route 666 times bot**\nPost your in-game screenshot with a caption like:\n"
        "`YourName | Track | Vehicle | 0:52.43`\n"
        "or use the **/addtime** command, which asks for each thing in turn (`/addtime timeattack`, `race` or `hardcore`).\n"
        "I check the time is really in the picture, add it to the Route 666 site, and show where it lands. "
        "If I'm not sure, I don't add anything. I look at the channel every few minutes, so replies are not instant.")
SLASH_HELP = ("**Route 666 times bot**\nUse the **/addtime** command to add a time: `/addtime timeattack`, `race` or "
              "`hardcore`. It asks for each thing in turn, and you attach your screenshot.\n"
              "I check the time is really in the picture, add it to the Route 666 site, and show where it lands. "
              "Plain screenshot posts are not read in this channel. I look at the channel every few minutes, so replies are not instant.")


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


def query_slash(m, bot_id):
    """A /leaderboard, /records or /empty post made by our own Worker: returns the caption, or None."""
    if not bot_id or str(m.get("author", {}).get("id")) != str(bot_id):
        return None
    content = m.get("content", "")
    if not content.startswith(QUERY_PREFIX):
        return None
    return content[len(QUERY_PREFIX):].split("\n")[0].strip()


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


BIN = "🗑️"
ADDED = "Added time"
ASSUMED = "_This is a 3-lap race time."


def _reply_body(m):
    c = m.get("content", "")
    return c.split("> ", 1)[1] if c.startswith("<@") and "> " in c else c


def _is_bin(r):
    return r["emoji"].get("name", "").replace("\ufe0f", "") == BIN.replace("\ufe0f", "")


def delete_requests(api, msgs, bot_id, now, log=lambda *a: None):
    """Bot replies that say 'Added time' where the person who posted the time has pressed the bin.
    Returns [(reply_message, caption, assumed_race)]. Only asks Discord who reacted when someone besides the bot did."""
    out = []
    by_id = {m["id"]: m for m in msgs}
    for m in msgs:
        if str(m.get("author", {}).get("id")) != str(bot_id) or not _reply_body(m).startswith(ADDED):
            continue
        if now - _ts(m) > MAX_AGE:
            continue
        bin_ = next((r for r in m.get("reactions", []) if _is_bin(r)), None)
        if not bin_ or bin_.get("count", 1) <= (1 if bin_.get("me") else 0):
            continue
        ref = (m.get("message_reference") or {}).get("message_id")
        if not ref:
            continue
        try:
            orig = by_id.get(ref) or api.message(ref)
            sl = slash(orig, bot_id)
            if sl:
                owner, caption = sl[0], sl[1]
            else:
                owner, caption = int(orig["author"]["id"]), orig.get("content", "")
            who = {int(u["id"]) for u in api.reaction_users(m["id"], BIN)}
        except Exception:
            continue
        if owner in who:
            out.append((m, caption, ASSUMED in m.get("content", "")))
        else:
            log("🗑️ on message %s was pressed, but not by the person who posted the time" % m["id"])
    return out


def pending(messages, now, bot_id=None, incomplete=None, slash_only=False):
    """Messages that need attention, oldest first."""
    out = []
    for m in messages:
        if _handled(m) or now - _ts(m) > MAX_AGE:
            continue
        if m.get("author", {}).get("bot"):
            if slash(m, bot_id) or query_slash(m, bot_id):
                out.append(m)
            continue
        if m.get("content", "").strip().lower() in HELP_WORDS:
            out.append(m)
        elif _images(m) and not slash_only and not (incomplete and incomplete(m.get("content", ""))):
            out.append(m)
    return sorted(out, key=_ts)


def answer_query(api, handler, m, caption, log=print):
    """Fills in a /leaderboard, /records or /empty post: the 'looking that up' message becomes the answer."""
    from .query import Query, QueryError
    mid = m["id"]
    try:
        api.react(mid, "⏳")  # claims it so a later run never answers twice
    except Exception as e:
        log("reaction failed: %r" % e)
    final = "✅"
    try:
        msgs = Query(handler.site).answer(caption)
    except QueryError as e:
        final, msgs = "❌", [str(e)]
    except Exception as e:
        log("query failed on message %s: %r" % (mid, e))
        final, msgs = "⚠️", ["Something went wrong on my side. Please try again later."]
    try:
        api.edit(mid, msgs[0])
    except Exception as e:
        log("edit failed, replying instead: %r" % e)
        api.reply(mid, msgs[0])
    for extra in msgs[1:]:
        try:
            api.reply(mid, extra)
        except Exception as e:
            log("reply failed: %r" % e)
    try:
        api.react(mid, final)
        api.unreact(mid, "⏳")
    except Exception as e:
        log("reaction failed: %r" % e)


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
    done = 0
    if not handler.cfg.delete_secret:
        log("DELETE_SECRET is not set, so the 🗑️ undo is off")
    if handler.cfg.delete_secret:
        for rm, caption, assumed in delete_requests(api, msgs, bot_id, now, log):
            log("removing the time from reply %s" % rm["id"])
            try:
                api.edit(rm["id"], "Removing that time…")  # first, so a later run can't do it twice
                text = handler.remove(caption, assumed)
            except Exception as e:
                log("remove failed: %r" % e)
                text = "I couldn't remove that time just now (%s)." % e
            try:
                api.edit(rm["id"], text)
            except Exception as e:
                log("edit failed: %r" % e)
            done += 1
    todo = pending(msgs, now, bot_id, incomplete_check(handler.site), handler.cfg.slash_only)
    for m in todo:
        mid = m["id"]
        qcap = query_slash(m, bot_id)
        if qcap is not None:
            answer_query(api, handler, m, qcap, log)
            done += 1
            continue
        sl = slash(m, bot_id)
        if not sl and m.get("content", "").strip().lower() in HELP_WORDS and not _images(m):
            api.react(mid, "ℹ️")
            api.reply(mid, SLASH_HELP if handler.cfg.slash_only else HELP)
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
            sent = api.reply(mid, "<@%d> %s" % (sl[0], text), ping=sl[0])
        else:
            sent = api.reply(mid, text)
        if final == "✅" and handler.cfg.delete_secret and sent:
            try:
                api.react(sent["id"], BIN)  # a ready-made button for taking the time back
            except Exception as e:
                log("bin reaction failed: %r" % e)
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
                msgs = api.messages(50)
                total += len(pending(msgs, now, api.me()["id"], incomplete, cfg.slash_only))
                if cfg.delete_secret:
                    dels = delete_requests(api, msgs, api.me()["id"], now, lambda t: print(t))
                    total += len(dels)
                    print("delete requests:", len(dels))
            else:
                total += run(cfg, api, handler)
        except Exception as e:
            failed += 1
            # one broken channel (for example the bot was removed from that server) must not stop the others
            print("::warning::Channel %s: %s" % (api.channel, e))
    if check:
        print("pending messages:", total)
        print("🗑️ undo is", "on" if cfg.delete_secret else "OFF (DELETE_SECRET is empty or missing)")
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

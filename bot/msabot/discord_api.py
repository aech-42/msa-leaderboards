"""The few Discord web calls the bot needs. No always-on connection: each run just reads the
latest messages in the channel, handles new ones, and goes away."""
import time
import urllib.parse

import requests

API = "https://discord.com/api/v10"


class DiscordAPI:
    def __init__(self, token, channel_id):
        self.token, self.channel = token, channel_id
        self.s = requests.Session()
        self.s.headers.update({"Authorization": "Bot " + token, "User-Agent": "DiscordBot (route666, 1.0)"})

    def _call(self, method, path, **kw):
        for _ in range(4):
            r = self.s.request(method, API + path, timeout=30, **kw)
            if r.status_code == 429:
                time.sleep(min(float(r.json().get("retry_after", 2)), 15) + 0.2)
                continue
            if r.status_code >= 400:
                raise RuntimeError("Discord said %s for %s %s" % (r.status_code, method, path))
            return r
        raise RuntimeError("Discord is rate limiting us")

    def me(self):
        if getattr(self, "_me", None) is None:
            self._me = self._call("GET", "/users/@me").json()
        return self._me

    def application(self):
        return self._call("GET", "/applications/@me").json()

    def messages(self, limit=50):
        return self._call("GET", "/channels/%s/messages?limit=%d" % (self.channel, limit)).json()

    def download(self, url):
        r = requests.get(url, timeout=60)
        r.raise_for_status()
        return r.content

    def react(self, message_id, emoji):
        e = urllib.parse.quote(emoji)
        self._call("PUT", "/channels/%s/messages/%s/reactions/%s/@me" % (self.channel, message_id, e))

    def unreact(self, message_id, emoji):
        e = urllib.parse.quote(emoji)
        self._call("DELETE", "/channels/%s/messages/%s/reactions/%s/@me" % (self.channel, message_id, e))

    def reply(self, message_id, text, ping=None):
        allowed = {"parse": [], "users": [str(ping)]} if ping else {"parse": []}
        return self._call("POST", "/channels/%s/messages" % self.channel, json={
            "content": text[:1900], "message_reference": {"message_id": message_id, "fail_if_not_exists": False},
            "allowed_mentions": allowed}).json()

    def send(self, text):
        """A plain post in the channel (used for the leaderboard update digest)."""
        return self._call("POST", "/channels/%s/messages" % self.channel,
                          json={"content": text[:1900], "allowed_mentions": {"parse": []}}).json()

    def message(self, message_id):
        return self._call("GET", "/channels/%s/messages/%s" % (self.channel, message_id)).json()

    def reaction_users(self, message_id, emoji):
        e = urllib.parse.quote(emoji)
        return self._call("GET", "/channels/%s/messages/%s/reactions/%s?limit=100" % (self.channel, message_id, e)).json()

    def edit(self, message_id, text):
        self._call("PATCH", "/channels/%s/messages/%s" % (self.channel, message_id),
                   json={"content": text[:1900], "allowed_mentions": {"parse": []}})

    def pins(self):
        """The pinned messages in the channel."""
        return self._call("GET", "/channels/%s/pins" % self.channel).json()

    def pin(self, message_id):
        self._call("PUT", "/channels/%s/pins/%s" % (self.channel, message_id))

    def send_embed(self, embed):
        return self._call("POST", "/channels/%s/messages" % self.channel,
                          json={"embeds": [embed], "allowed_mentions": {"parse": []}}).json()

    def edit_embed(self, message_id, embed):
        self._call("PATCH", "/channels/%s/messages/%s" % (self.channel, message_id),
                   json={"embeds": [embed], "allowed_mentions": {"parse": []}})

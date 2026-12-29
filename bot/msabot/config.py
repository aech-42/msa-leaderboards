import os


def _load_env_file(path=".env"):
    """Tiny .env reader so no extra package is needed."""
    if not os.path.exists(path):
        return
    for line in open(path, encoding="utf-8"):
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


_load_env_file()


class Config:
    def __init__(self, env=None):
        e = env if env is not None else os.environ
        self.token = e.get("DISCORD_TOKEN", "")
        self.channel_id = int(e.get("CHANNEL_ID", "0") or 0)
        self.site_url = e.get("SITE_URL", "").rstrip("/")
        self.supabase_url = e.get("SUPABASE_URL", "").rstrip("/")
        self.supabase_key = e.get("SUPABASE_KEY", "")
        self.max_per_hour = int(e.get("MAX_PER_HOUR", "8") or 8)
        self.verify_mode = e.get("VERIFY_MODE", "track_or_name")
        self.port = int(e.get("PORT", "0") or 0)  # only for hosts that insist on an open port

    def missing(self):
        out = []
        for name, val in (("DISCORD_TOKEN", self.token), ("CHANNEL_ID", self.channel_id),
                          ("SITE_URL", self.site_url), ("SUPABASE_URL", self.supabase_url),
                          ("SUPABASE_KEY", self.supabase_key)):
            if not val:
                out.append(name)
        return out

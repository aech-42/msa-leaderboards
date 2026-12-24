"""A tiny stand-in for joban123's site, built from a data/raw.json, so the updater can be tested without
touching the real site. It reproduces the page structure the updater reads."""
import datetime as dt, html, json, threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlparse

HEAD = ('<html><body><div class="framenavi"><table><tr><td colspan="8"><h3>Apocalypse test page</h3></td></tr>'
        '<tr><th><a href="x">As Default</a></th><th>Compare</th></tr></table><p></div><div class="results"><table>')
FOOT = '</table></div><p>Processing time: 0.01 s; Last change from %s (TA) and 2026-06-10 23:45:33 (Speed); &copy joban123</p></body></html>'


def fmt(cs):
    t, s = cs % 100, cs // 100
    h, s = divmod(s, 3600)
    m, sec = divmod(s, 60)
    return ("%d:%02d" % (h, m) if h else str(m)) + ":%02d.%02d" % (sec, t)


def when(ep):
    return dt.datetime.fromtimestamp(ep, dt.timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


class Site:
    def __init__(self, raw, stamp):
        self.raw, self.stamp, self.requests, self.agents = raw, stamp, [], set()
        self.hist = {}
        for r, ti, vi, cs, diff, ep in raw["history"]:
            self.hist.setdefault(raw["names"][r], []).append((ti, vi, cs, diff, ep))

    def cc(self, name):
        c = self.raw["countries"].get(name, "")
        return '<img src="image.php?name=%s-32.png" title="x" alt="%s">' % (c, c) if c else ""

    def page(self, q):
        raw, names = self.raw, self.raw["names"]
        g = lambda k, d=None: (q.get(k) or [d])[0]
        rows = ""
        th = "<tr><th>POSITION</th><th>RACER</th></tr>"
        if "msa_all" in q:
            rows = "<tr><td>1</td><td align='left'><a href='x'>someone</a></td><td></td><td>1:00:00.00</td><td>2020-01-01 00:00:00</td></tr>"
        elif "msa_fastest" in q:
            t, v = int(g("tracks")), int(g("vehicles"))
            for i, (r, cs, ep) in enumerate(raw["classBoards"].get("%d_%d" % (t, v), [])):
                n = names[r]
                rows += "<tr><td>%d</td><td align='left'><a href='m?player=%s'>%s</a></td><td align='left'>%s</td><td>%s</td><td>%s</td><td>%s</td></tr>" % (
                    i + 1, n, html.escape(n), self.cc(n), raw["vehicles"][v - 1], fmt(cs), when(ep))
        elif "msa_player_ta_diff" in q:
            for ti, vi, cs, diff, ep in self.hist.get(g("player"), []):
                d = "n/a" if diff is None else ("%s%d.%02d s" % ("-" if diff < 0 else "+", abs(diff) // 100, abs(diff) % 100) if abs(diff) < 6000 else "%s%s s" % ("-" if diff < 0 else "+", fmt(abs(diff))))
                rows += "<tr><td>%s</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td></tr>" % (raw["tracks"][ti], raw["vehicles"][vi], fmt(cs), d, when(ep))
            rows += "<tr><td>%s's country is</td><td><select><option>-</option></select></td><td></td></tr>" % g("player")
        elif "msa_fastest_olympics" in q:
            for r in raw["olympics"]:
                rows += "<tr><td>%s</td><td align='left'><a href='x'><img src='i' alt='zz'> %s</a></td><td>%s</td><td>%s</td><td>%s</td></tr>" % tuple(r)
        elif "msa_hardcore" in q:
            if g("tracks"):
                lst = raw["hardcoreTracks"].get(g("tracks"), [])
            else:
                lst = raw["hardcoreOverall"]
            for pos, r, cs, ep in lst:
                n = names[r]
                rows += "<tr><td>%d</td><td align='left'><a href='x'>%s</a></td><td align='left'>%s</td><td>%s</td><td>%s</td></tr>" % (pos, html.escape(n), self.cc(n), fmt(cs), when(ep))
        elif "msa_fastest_r" in q:
            key = "%s%s_fast_%s" % (g("online", "N"), g("perks", "N"), g("tracks", "all"))
            for rw in raw["race"].get(key, {"rows": []})["rows"]:
                n = rw[1]
                cells = rw[:2] + [None] + rw[3:]
                rows += "<tr><td>%s</td><td align='left'><a href='x'>%s</a></td><td align='left'>%s</td>%s</tr>" % (
                    rw[0], html.escape(n), self.cc(n), "".join("<td>%s</td>" % c for c in rw[3:]))
        elif "msa_all_r" in q:
            rv = raw["raceVehicle"]
            for i, (r, cs, d) in enumerate(rv["b"].get("%s_%s" % (g("tracks"), g("vehicles")), [])):
                n = rv["n"][r]
                rows += "<tr><td>%d</td><td align='left'><a href='x'>%s</a></td><td align='left'>%s</td><td>%s</td><td>%s 12:00:00</td></tr>" % (i + 1, html.escape(n), self.cc(n), fmt(cs), d)
        return HEAD + th + rows + FOOT % self.stamp

    def serve(self):
        site = self

        class H(BaseHTTPRequestHandler):
            def do_GET(self):
                u = urlparse(self.path)
                q = parse_qs(u.query)
                site.requests.append(q)
                site.agents.add(self.headers.get("User-Agent", ""))
                body = site.page(q).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *a):
                pass
        self.httpd = HTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        return "http://127.0.0.1:%d/" % self.httpd.server_address[1]

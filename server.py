"""FPL Assistant, stage 1. Run: python server.py  then open http://localhost:8000"""
import json, os, time, urllib.request, urllib.error
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlparse, parse_qs
import model

API = "https://fantasy.premierleague.com/api/"
CACHE = {}

def fpl(path, ttl=300):
    hit = CACHE.get(path)
    if hit and time.time() - hit[0] < ttl:
        return hit[1]
    req = urllib.request.Request(API + path, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=20) as r:
        data = json.load(r)
    CACHE[path] = (time.time(), data)
    return data

def team_report(team_id, free):
    boot = fpl("bootstrap-static/")
    entry = fpl(f"entry/{team_id}/")
    gw = entry.get("current_event")
    if not gw:
        raise ValueError("This team has no played gameweek yet.")
    picks = fpl(f"entry/{team_id}/event/{gw}/picks/")
    # A Free Hit squad is temporary, so use the gameweek before it
    if picks.get("active_chip") == "freehit" and gw > 1:
        picks = fpl(f"entry/{team_id}/event/{gw - 1}/picks/")
    report = model.analyse(boot, fpl("fixtures/"), picks, free)
    report["team"] = {"name": entry.get("name"), "rank": entry.get("summary_overall_rank"),
                      "points": entry.get("summary_overall_points"), "picks_from_gw": gw}
    report["updated"] = time.strftime("%Y-%m-%d %H:%M")
    return report

class Handler(BaseHTTPRequestHandler):
    def send(self, code, body, kind="application/json"):
        self.send_response(code)
        self.send_header("Content-Type", kind + "; charset=utf-8")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        url = urlparse(self.path)
        if url.path == "/":
            here = os.path.dirname(os.path.abspath(__file__))
            with open(os.path.join(here, "index.html"), "rb") as f:
                return self.send(200, f.read(), "text/html")
        if url.path != "/api/team":
            return self.send(404, b'{"error":"Not found"}')
        q = parse_qs(url.query)
        try:
            team_id = int(q["id"][0])
            free = max(1, min(5, int(q.get("free", ["1"])[0])))
            self.send(200, json.dumps(team_report(team_id, free)).encode())
        except urllib.error.HTTPError as e:
            msg = "Team ID not found." if e.code == 404 else f"FPL API returned {e.code}. Try again shortly."
            self.send(502, json.dumps({"error": msg}).encode())
        except (KeyError, ValueError) as e:
            self.send(400, json.dumps({"error": f"Could not analyse: {e}"}).encode())
        except OSError:
            self.send(502, b'{"error":"Cannot reach the FPL API. Check your connection."}')

if __name__ == "__main__":
    port = int(os.environ.get("PORT", 8000))
    host = "0.0.0.0" if "PORT" in os.environ else "127.0.0.1"
    print(f"Open http://localhost:{port}")
    ThreadingHTTPServer((host, port), Handler).serve_forever()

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

ASKED = []  # times of recent questions

def ask(report, question):
    key = os.environ.get("GROQ_API_KEY")
    if not key:
        raise ValueError("AI is not set up: add GROQ_API_KEY in Render.")
    ASKED[:] = [t for t in ASKED if time.time() - t < 3600]
    if len(ASKED) >= 20:
        raise ValueError("Question limit reached. Try again in an hour.")
    ASKED.append(time.time())
    moves = lambda ms: [f'{m["out"]["name"]} -> {m["in"]["name"]} (+{m["gain"]})' for m in ms]
    data = {"gameweek": report["gw"], "bank": report["bank"], "free_transfers": report["free_transfers"],
            "columns": "name|club|position(1 GK,2 DEF,3 MID,4 FWD)|price|next_gw_estimate|5_gw_estimate|chance_of_playing|news",
            "my_squad": report["squad_lines"], "other_players": report["others"],
            "suggested_plan": moves(report["plan"]), "best_single_moves": moves(report["single"]),
            "captain_options": [p["name"] for p in report["captains"]]}
    system = ("You are a Fantasy Premier League assistant. Use only the JSON data given. "
              "Never invent numbers, fixtures or news. If something is not in the data, say it is not available. "
              "Do not calculate points hits. next and five are estimates. "
              "The question may spell player names in Arabic: match them to the names in the data. "
              "Answer briefly in the language of the question.")
    body = {"model": os.environ.get("GROQ_MODEL", "openai/gpt-oss-120b"), "temperature": 0.2,
            "messages": [{"role": "system", "content": system},
                         {"role": "user", "content": question[:300] + "\n\nDATA:\n" + json.dumps(data, ensure_ascii=False)}]}
    req = urllib.request.Request("https://api.groq.com/openai/v1/chat/completions", json.dumps(body).encode(),
                                 {"Authorization": "Bearer " + key, "Content-Type": "application/json",
                                  "User-Agent": "fpl-assistant/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.load(r)["choices"][0]["message"]["content"]
    except urllib.error.HTTPError as e:
        raise ValueError(f"The AI service returned error {e.code}.")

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
        if url.path not in ("/api/team", "/api/ask"):
            return self.send(404, b'{"error":"Not found"}')
        q = parse_qs(url.query)
        try:
            team_id = int(q["id"][0])
            free = max(1, min(5, int(q.get("free", ["1"])[0])))
            report = team_report(team_id, free)
            if url.path == "/api/ask":
                report["free_transfers"] = free
                report = {"answer": ask(report, q["q"][0])}
            self.send(200, json.dumps(report).encode())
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

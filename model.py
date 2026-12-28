"""A simple, transparent estimate. Predictions, not facts."""
HORIZON = 5

def analyse(boot, fixtures, picks, free):
    events = boot["events"]
    nxt = next((e for e in events if e["is_next"]), None)
    if not nxt:
        raise ValueError("No upcoming gameweek.")
    clubs = {t["id"]: t["short_name"] for t in boot["teams"]}
    games = {}  # (club, gw) -> [(opponent label, difficulty)]
    for f in fixtures:
        gw = f.get("event")
        if gw is None or not nxt["id"] <= gw < nxt["id"] + HORIZON:
            continue
        games.setdefault((f["team_h"], gw), []).append((clubs[f["team_a"]] + " (H)", f["team_h_difficulty"]))
        games.setdefault((f["team_a"], gw), []).append((clubs[f["team_h"]] + " (A)", f["team_a_difficulty"]))

    def build(p):
        chance = p.get("chance_of_playing_next_round")
        if chance is None:
            chance = 100 if p["status"] == "a" else 0
        rate = 0.5 * float(p["form"]) + 0.5 * float(p["points_per_game"])
        weeks = []
        for gw in range(nxt["id"], nxt["id"] + HORIZON):
            weeks.append(sum(rate * (1 + (3 - d) * 0.15) for _, d in games.get((p["team"], gw), [])))
        # Next gameweek: use FPL's own ep_next, which already allows for availability
        first = float(p.get("ep_next") or 0)
        # Later gameweeks: a doubtful player is discounted by half as much
        later = sum(weeks[1:]) * (0.5 + chance / 200)
        opp = games.get((p["team"], nxt["id"]), [])
        factor = 0.5 + chance / 200
        diffs = [d for gw in range(nxt["id"], nxt["id"] + HORIZON) for _, d in games.get((p["team"], gw), [])]
        return {"form": float(p["form"]), "fdr": round(sum(diffs) / len(diffs), 1) if diffs else None,
                "fall": p.get("cost_change_event", 0) < 0, "by_gw": [first] + [w * factor for w in weeks[1:]], "id": p["id"], "name": p["web_name"], "club": clubs[p["team"]], "team": p["team"],
                "pos": p["element_type"], "price": p["now_cost"] / 10, "chance": chance,
                "news": p.get("news", ""), "next": round(first, 1), "five": round(first + later, 1),
                "opponents": ", ".join(o for o, _ in opp) or "Blank"}

    players = {p["id"]: build(p) for p in boot["elements"]}
    squad = [players[x["element"]] for x in picks["picks"]]
    bank = picks["entry_history"]["bank"] / 10

    # Best XI for next gameweek under formation rules
    ranked = sorted(squad, key=lambda p: -p["next"])
    by = {i: [p for p in ranked if p["pos"] == i] for i in (1, 2, 3, 4)}
    xi = by[1][:1] + by[2][:3] + by[3][:2] + by[4][:1]
    limit = {2: 5, 3: 5, 4: 3}
    for p in ranked:
        if len(xi) < 11 and p not in xi and p["pos"] != 1 and sum(x["pos"] == p["pos"] for x in xi) < limit[p["pos"]]:
            xi.append(p)
    bench = sorted([p for p in squad if p not in xi], key=lambda p: (p["pos"] != 1, -p["next"]))
    captains = sorted(xi, key=lambda p: -p["next"])[:5]

    def value(team):
        """Projected points of the best legal XI, chosen afresh each gameweek."""
        total = 0
        for w in range(HORIZON):
            pos = {1: [], 2: [], 3: [], 4: []}
            for p in team:
                pos[p["pos"]].append(p["by_gw"][w])
            for scores in pos.values():
                scores.sort(reverse=True)
            rest = sorted(pos[2][3:] + pos[3][2:] + pos[4][1:], reverse=True)
            total += sum(pos[1][:1] + pos[2][:3] + pos[3][:2] + pos[4][:1] + rest[:4])
        return total

    def moves(current, money, used_out):
        ids = {p["id"] for p in current}
        found = []
        base = value(current)
        for out in current:
            if out["id"] in used_out:
                continue
            for new in players.values():
                if new["id"] in ids or new["pos"] != out["pos"] or new["price"] > out["price"] + money + 1e-9:
                    continue
                if new["chance"] < 75 or sum(p["team"] == new["team"] for p in current if p != out) >= 3:
                    continue
                if new["five"] <= out["five"]:
                    continue
                gain = value([new if p is out else p for p in current]) - base
                if gain >= 0.5:
                    found.append({"out": out, "in": new, "gain": round(gain, 1),
                                  "bank_after": round(money + out["price"] - new["price"], 1)})
        return sorted(found, key=lambda m: -m["gain"])

    # Plan: pick the best move repeatedly (greedy, not every combination)
    plan, current, money, done = [], list(squad), bank, set()
    for _ in range(free):
        options = moves(current, money, done)
        if not options or options[0]["gain"] < 2:
            break
        m = options[0]
        plan.append(m)
        current = [m["in"] if p == m["out"] else p for p in current]
        money = m["bank_after"]
        done.add(m["in"]["id"])

    def line(p):
        return f'{p["name"]}|{p["club"]}|{p["pos"]}|{p["price"]}|{p["next"]}|{p["five"]}|{p["chance"]}|{p["news"]}'
    top = {p["id"] for p in sorted(players.values(), key=lambda p: -p["five"])[:50]}
    top |= {e["id"] for e in boot["elements"] if float(e.get("selected_by_percent") or 0) >= 8}
    others = [line(players[i]) for i in sorted(top)]

    return {"others": others, "squad_lines": [line(p) for p in squad], "gw": nxt["id"], "deadline": nxt["deadline_time"], "bank": bank, "xi": sorted(xi, key=lambda p: p["pos"]),
            "bench": bench, "captains": captains, "single": moves(squad, bank, set())[:5], "plan": plan,
            "total": round(sum(p["next"] for p in xi) + captains[0]["next"], 1)}

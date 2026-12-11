"""Client for the Jolpica F1 API (Ergast-compatible): schedule, results, standings, circuits."""
import threading
import time
from collections import Counter
from datetime import date, datetime, timezone

import requests

BASE_URL = "https://api.jolpi.ca/ergast/f1"
CONTACT = "your-email@example.com"  # put a real address here; Jolpica uses it to identify clients
HEADERS = {"User-Agent": f"my-f1-tracker/0.1 ({CONTACT})"}
PAGE_SIZE = 100  # Jolpica's max per request


MIN_INTERVAL = 0.3  # Jolpica allows bursts of 4 requests/second; stay under that
_throttle_lock = threading.Lock()
_last_request = 0.0


def _wait_turn():
    """Space requests out so a page that needs several calls doesn't trip the rate limit."""
    global _last_request
    with _throttle_lock:
        delay = _last_request + MIN_INTERVAL - time.monotonic()
        if delay > 0:
            time.sleep(delay)
        _last_request = time.monotonic()


def _get(path, **params):
    """GET one Jolpica endpoint and return its MRData. Retries once if rate limited (429)."""
    for attempt in range(2):
        _wait_turn()
        resp = requests.get(f"{BASE_URL}/{path}.json", params=params, headers=HEADERS, timeout=10)
        if resp.status_code != 429 or attempt == 1:
            break
        time.sleep(1.5)
    resp.raise_for_status()
    return resp.json()["MRData"]


def _total(path):
    """How many rows Jolpica reports for a query, without downloading them."""
    return int(_get(path, limit=1)["total"])


def _all_races(path):
    """Follow Jolpica's pagination and return every race in a RaceTable."""
    races, offset = [], 0
    while True:
        data = _get(path, limit=PAGE_SIZE, offset=offset)
        races.extend(data["RaceTable"]["Races"])
        offset += PAGE_SIZE
        if offset >= int(data["total"]):
            return races


# ---------------------------------------------------------------- schedule

def get_season_races(season):
    """Raw race list for a season (safe to cache)."""
    return _all_races(str(season))


def _date_range(start, end):
    if start == end:
        return f"{start:%b} {start.day}"
    if start.month == end.month:
        return f"{start:%b} {start.day}–{end.day}"
    return f"{start:%b} {start.day} – {end:%b} {end.day}"


SESSION_LABELS = (
    ("FirstPractice", "Practice 1"),
    ("SecondPractice", "Practice 2"),
    ("ThirdPractice", "Practice 3"),
    ("SprintQualifying", "Sprint Qualifying"),
    ("SprintShootout", "Sprint Shootout"),
    ("Sprint", "Sprint"),
    ("Qualifying", "Qualifying"),
)


def _start_iso(block):
    """UTC start time like 2026-12-06T13:00:00Z, or None when Jolpica has no time."""
    if block.get("time"):
        return f"{block['date']}T{block['time']}"
    return None


def _sessions(race):
    """The weekend's sessions in start order, ending with the race."""
    found = [{"name": label, "date": date.fromisoformat(race[key]["date"]), "iso": _start_iso(race[key])}
             for key, label in SESSION_LABELS if key in race]
    found.append({"name": "Race", "date": date.fromisoformat(race["date"]), "iso": _start_iso(race)})
    return sorted(found, key=lambda x: (x["date"], x["iso"] or ""))


def annotate_weekends(races, today=None):
    """Turn raw races into display rows marked past / next / upcoming.

    Run this on every request (don't cache its output) so "next" stays accurate.
    """
    today = today or datetime.now(timezone.utc).date()
    found_next = False
    rows = []
    for race in races:
        race_day = date.fromisoformat(race["date"])
        # every session block (FirstPractice, Qualifying, Sprint...) has its own date
        dates = [race_day] + [date.fromisoformat(v["date"]) for v in race.values()
                              if isinstance(v, dict) and "date" in v]
        start, end = min(dates), max(dates)

        if race_day < today:
            status = "past"
        elif not found_next:
            status, found_next = "next", True
        else:
            status = "upcoming"

        circuit = race["Circuit"]
        loc = circuit.get("Location", {})
        rows.append({
            "round": race["round"],
            "name": race["raceName"],
            "circuit_id": circuit["circuitId"],
            "circuit_name": circuit["circuitName"],
            "locality": loc.get("locality", ""),
            "country": loc.get("country", ""),
            "date_range": _date_range(start, end),
            "start_iso": _start_iso(race),
            "sessions": _sessions(race),
            "status": status,
        })
    return rows



# ----------------------------------------------------------------- results

def get_season_results(season):
    """Every race result for a season, one entry per round.

    Results come back in pages, so a race can be split across two pages;
    the pieces are merged by round.
    """
    races_by_round = {}
    offset = 0
    while True:
        data = _get(f"{season}/results", limit=PAGE_SIZE, offset=offset)
        for race in data["RaceTable"]["Races"]:
            rnd = race["round"]
            if rnd not in races_by_round:
                races_by_round[rnd] = race
            else:
                races_by_round[rnd]["Results"].extend(race["Results"])
        offset += PAGE_SIZE
        if offset >= int(data["total"]):
            break
    return list(races_by_round.values())


def get_latest_race(season):
    """The most recent completed race: podium and fastest lap, or None before round 1."""
    races = _get(f"{season}/last/results", limit=PAGE_SIZE)["RaceTable"]["Races"]
    if not races:
        return None
    race = races[0]
    podium = []
    for r in race["Results"][:3]:
        driver = r["Driver"]
        podium.append({
            "position": r["position"],
            "name": f"{driver['givenName']} {driver['familyName']}",
            "code": driver.get("code", ""),
            "team": r["Constructor"]["name"],
            "time": (r.get("Time") or {}).get("time") or r.get("status", ""),
        })
    fastest = None
    for r in race["Results"]:
        lap = r.get("FastestLap")
        if lap and lap.get("rank") == "1":
            fastest = {
                "name": f"{r['Driver']['givenName']} {r['Driver']['familyName']}",
                "time": lap.get("Time", {}).get("time", ""),
            }
            break
    return {
        "round": race["round"],
        "name": race["raceName"],
        "date": date.fromisoformat(race["date"]),
        "circuit_id": race["Circuit"]["circuitId"],
        "circuit_name": race["Circuit"]["circuitName"],
        "podium": podium,
        "fastest_lap": fastest,
    }


# --------------------------------------------------------------- standings

def _with_gap(standings):
    """Add each entry's points gap to the leader ("LEADER", "-12", ...)."""
    if standings:
        leader_points = float(standings[0]["points"])
        for item in standings:
            diff = leader_points - float(item["points"])
            item["gap"] = "LEADER" if diff == 0 else f"-{diff:g}"
    return standings


def get_season_standings(season):
    """Driver and constructor standings after the latest round of a season."""
    drivers = _get(f"{season}/driverstandings", limit=PAGE_SIZE)["StandingsTable"]["StandingsLists"]
    # constructors' standings only exist from 1958, so this list can be empty
    teams = _get(f"{season}/constructorstandings", limit=PAGE_SIZE)["StandingsTable"]["StandingsLists"]
    return {
        "drivers": _with_gap(drivers[0]["DriverStandings"]) if drivers else [],
        "constructors": _with_gap(teams[0]["ConstructorStandings"]) if teams else [],
        "round": drivers[0].get("round") if drivers else None,
    }

# ------------------------------------------------------------------ drivers

def get_season_drivers(season):
    """Everyone who drove in a season (used to match OpenF1 drivers to Jolpica ids)."""
    return _get(f"{season}/drivers", limit=PAGE_SIZE)["DriverTable"]["Drivers"]


def find_driver_id(drivers, code=None, last_name=None):
    """Match an OpenF1 driver to a Jolpica driverId: 3-letter code first, then a unique surname."""
    code = (code or "").upper()
    if code:
        for d in drivers:
            if d.get("code", "").upper() == code:
                return d["driverId"]
    last = (last_name or "").casefold()
    matches = [d for d in drivers if d["familyName"].casefold() == last] if last else []
    return matches[0]["driverId"] if len(matches) == 1 else None


def get_driver_career(driver_id, ongoing_season=None):
    """Career totals plus season-by-season standings for one driver (None if unknown).

    ongoing_season: a season that isn't finished yet. Leading its standings doesn't
    count as a title. Makes about 8 requests plus one per season raced, so cache the result.
    """
    base = f"drivers/{driver_id}"
    drivers = _get(base)["DriverTable"]["Drivers"]
    if not drivers:
        return None
    # Jolpica rejects a driver's standings across all seasons, so fetch them one season at a time
    seasons_raced = _get(f"{base}/seasons", limit=PAGE_SIZE)["SeasonTable"]["Seasons"]
    standings = []
    for item in seasons_raced:
        data = _get(f"{item['season']}/{base}/driverstandings", limit=PAGE_SIZE)
        standings.extend(data["StandingsTable"]["StandingsLists"])
    counts = {
        "wins": _total(f"{base}/results/1"),
        "second": _total(f"{base}/results/2"),
        "third": _total(f"{base}/results/3"),
        "entries": _total(f"{base}/results"),
        "poles": _total(f"{base}/qualifying/1"),
        "fastest_laps": _total(f"{base}/fastest/1/results"),
    }
    return build_career(drivers[0], standings, counts, ongoing_season)


def _format_points(value):
    return f"{value:,.1f}".rstrip("0").rstrip(".")


def build_career(info, standings, counts, ongoing_season=None, today=None):
    today = today or datetime.now(timezone.utc).date()

    seasons = []
    total_points = 0.0
    best_finish = None
    for entry_list in standings:
        entries = entry_list.get("DriverStandings") or []
        if not entries:
            continue
        entry = entries[0]
        year = int(entry_list["season"])
        position = str(entry.get("position", ""))
        try:
            points = float(entry.get("points", 0))
        except ValueError:
            points = 0.0
        total_points += points
        if position.isdigit():
            best_finish = int(position) if best_finish is None else min(best_finish, int(position))
        seasons.append({
            "season": year,
            "team": " / ".join(c["name"] for c in entry.get("Constructors", [])),
            "position": entry.get("positionText") or position,
            "points": _format_points(points),
            "wins": int(entry.get("wins", 0)),
            "champion": position == "1" and year != ongoing_season,
        })
    seasons.sort(key=lambda s: s["season"], reverse=True)
    titles = [s["season"] for s in seasons if s["champion"]]

    try:
        born = date.fromisoformat(info["dateOfBirth"])
    except (KeyError, TypeError, ValueError):
        born = None
    age = None
    if born:
        age = today.year - born.year - ((today.month, today.day) < (born.month, born.day))

    return {
        "name": f'{info.get("givenName", "")} {info.get("familyName", "")}'.strip(),
        "nationality": info.get("nationality", ""),
        "wiki_url": info.get("url", ""),
        "born": f"{born.day} {born:%b} {born.year}" if born else "",
        "age": age,
        "titles": titles,
        "title_count": len(titles),
        "wins": counts["wins"],
        "podiums": counts["wins"] + counts["second"] + counts["third"],
        "poles": counts["poles"],
        "fastest_laps": counts["fastest_laps"],
        "entries": counts["entries"],
        "points": _format_points(total_points),
        "best_finish": best_finish,
        "first_season": seasons[-1]["season"] if seasons else None,
        "last_season": seasons[0]["season"] if seasons else None,
        "seasons_count": len(seasons),
        "seasons": seasons,
    }


# ----------------------------------------------------------------- circuit

def get_circuit_detail(circuit_id):
    """Circuit info plus winners and fastest laps across every F1 race held there.

    Returns None if Jolpica doesn't know the circuit.
    """
    circuits = _get(f"circuits/{circuit_id}")["CircuitTable"]["Circuits"]
    if not circuits:
        return None
    winners = _all_races(f"circuits/{circuit_id}/results/1")
    fastest = _all_races(f"circuits/{circuit_id}/fastest/1/results")
    return build_history(circuits[0], winners, fastest)


def _lap_seconds(text):
    try:
        minutes, seconds = text.split(":")
        return int(minutes) * 60 + float(seconds)
    except (ValueError, AttributeError):
        return None


def _top(counter):
    """The name(s) with the most entries, e.g. {'names': ['Lewis Hamilton'], 'count': 8}."""
    if not counter:
        return None
    best = max(counter.values())
    return {"names": sorted(n for n, c in counter.items() if c == best), "count": best}


def _leaderboard(counter, limit=5):
    """Top entries as [{'name', 'count', 'pct'}], pct relative to the leader (for a bar)."""
    ranked = sorted(counter.items(), key=lambda kv: (-kv[1], kv[0]))[:limit]
    if not ranked:
        return []
    best = ranked[0][1]
    return [{"name": n, "count": c, "pct": round(c / best * 100)} for n, c in ranked]


def _add_pace_bars(laps):
    """Give each fastest lap a 40-100 'bar' value: the quicker the lap, the fuller the bar."""
    seconds = [l["seconds"] for l in laps if l["seconds"] is not None]
    if not seconds:
        return
    slowest, fastest = max(seconds), min(seconds)
    for lap in laps:
        if lap["seconds"] is None:
            lap["bar"] = 0
        elif slowest == fastest:
            lap["bar"] = 100
        else:
            lap["bar"] = 40 + round(60 * (slowest - lap["seconds"]) / (slowest - fastest))


def _map(loc):
    try:
        lat, lon = float(loc["lat"]), float(loc["long"])
    except (KeyError, TypeError, ValueError):
        return None
    return {
        "lat": f"{lat:.5f}",
        "lon": f"{lon:.5f}",
        "bbox": f"{lon - 0.03:.5f},{lat - 0.018:.5f},{lon + 0.03:.5f},{lat + 0.018:.5f}",
    }


def build_history(circuit, winner_races, fastest_races):
    loc = circuit.get("Location", {})

    winners = []
    for race in winner_races:
        results = race.get("Results") or []
        if not results:
            continue
        res = results[0]
        winners.append({
            "season": int(race["season"]),
            "round": int(race["round"]),
            "race_name": race["raceName"],
            "driver": f'{res["Driver"]["givenName"]} {res["Driver"]["familyName"]}',
            "constructor": res["Constructor"]["name"],
        })
    winners.sort(key=lambda w: (w["season"], w["round"]), reverse=True)

    laps = []
    for race in fastest_races:
        results = race.get("Results") or []
        fl = results[0].get("FastestLap") if results else None
        if not fl or not fl.get("Time"):
            continue
        res = results[0]
        laps.append({
            "season": int(race["season"]),
            "round": int(race["round"]),
            "driver": f'{res["Driver"]["givenName"]} {res["Driver"]["familyName"]}',
            "constructor": res["Constructor"]["name"],
            "time": fl["Time"]["time"],
            "seconds": _lap_seconds(fl["Time"]["time"]),
            "speed": (fl.get("AverageSpeed") or {}).get("speed", ""),
        })
    laps.sort(key=lambda l: (l["season"], l["round"]), reverse=True)

    timed = [l for l in laps if l["seconds"] is not None]
    lap_record = min(timed, key=lambda l: l["seconds"]) if timed else None
    _add_pace_bars(laps)

    seasons = [w["season"] for w in winners]
    return {
        "id": circuit["circuitId"],
        "name": circuit["circuitName"],
        "locality": loc.get("locality", ""),
        "country": loc.get("country", ""),
        "wiki_url": circuit.get("url", ""),
        "map": _map(loc),
        "races_held": len(winners),
        "first_year": min(seasons) if seasons else None,
        "last_year": max(seasons) if seasons else None,
        "top_drivers": _top(Counter(w["driver"] for w in winners)),
        "top_constructors": _top(Counter(w["constructor"] for w in winners)),
        "driver_board": _leaderboard(Counter(w["driver"] for w in winners)),
        "team_board": _leaderboard(Counter(w["constructor"] for w in winners)),
        "lap_record": lap_record,
        "fastest_laps": laps,
        "winners": winners,
    }
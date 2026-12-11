"""Client for the Jolpica F1 API (Ergast-compatible): schedule, results, standings, circuits."""
from collections import Counter
from datetime import date, datetime, timezone

import requests

BASE_URL = "https://api.jolpi.ca/ergast/f1"
CONTACT = "your-email@example.com"  # put a real address here; Jolpica uses it to identify clients
HEADERS = {"User-Agent": f"my-f1-tracker/0.1 ({CONTACT})"}
PAGE_SIZE = 100  # Jolpica's max per request


def _get(path, **params):
    resp = requests.get(f"{BASE_URL}/{path}.json", params=params, headers=HEADERS, timeout=10)
    resp.raise_for_status()
    return resp.json()["MRData"]


def _all_races(path):
    """Follow Jolpica's pagination and return every race in a RaceTable."""
    races, offset = [], 0
    while True:
        data = _get(path, limit=PAGE_SIZE, offset=offset)
        races.extend(data["RaceTable"]["Races"])
        offset += PAGE_SIZE
        if offset >= int(data["total"]):
            return races


# schedule

def get_season_races(season):
    """Raw race list for a season (safe to cache)."""
    return _all_races(str(season))


def _date_range(start, end):
    if start == end:
        return f"{start:%b} {start.day}"
    if start.month == end.month:
        return f"{start:%b} {start.day}–{end.day}"
    return f"{start:%b} {start.day} – {end:%b} {end.day}"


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
            "status": status,
        })
    return rows



# results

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


# standings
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

# circuit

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
        "lap_record": lap_record,
        "fastest_laps": laps,
        "winners": winners,
    }
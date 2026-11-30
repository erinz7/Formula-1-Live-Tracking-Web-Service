from django.shortcuts import render, redirect
import requests
from django.core.cache import cache
from datetime import datetime, timedelta, timezone

JOLPICA_URL = "https://api.jolpi.ca/ergast/f1/{season}.json"
HEADERS = {"User-Agent": "my-f1-tracker/0.1 (your-email@example.com)"}
SEASON = "2026"
RACE_DURATION = timedelta(hours=3)

def parse_start(race):
    # Jolpica times look like "13:00:00Z"; fall back to midnight UTC if missing
    start = datetime.fromisoformat(f"{race['date']}T{race.get('time', '00:00:00Z')}")
    if start.tzinfo is None:
        start = start.replace(tzinfo=timezone.utc)
    return start

def annotate(races):
    """Mark each race as past / next / upcoming. Runs on every request."""
    now = datetime.now(timezone.utc)
    found_next = False
    result = []
    for race in races:
        race = dict(race)  # copy so the cached data is never modified
        start = parse_start(race)
        race["start_iso"] = start.isoformat()
        if start + RACE_DURATION < now:
            race["status"] = "past"
        elif not found_next:
            race["status"] = "next"
            found_next = True
        else:
            race["status"] = "upcoming"
        result.append(race)
    return result

def get_annotated_schedule(season=SEASON):
    races = cache.get_or_set(
        f"f1_schedule_{season}",
        lambda: fetch_schedule(season),
        timeout=60 * 60 * 6,
    )
    return annotate(races)

def home(request):
    races = get_annotated_schedule()
    next_race = next((r for r in races if r["status"] == "next"), None)
    return render(request, "app/home.html", {
        "season": SEASON,
        "next_race": next_race,
    })

def live(request):
    return render(live, 'app/live.html')

def fetch_schedule(season):
    resp = requests.get(JOLPICA_URL.format(season=season), headers=HEADERS, timeout=10)
    resp.raise_for_status()
    return resp.json()["MRData"]["RaceTable"]["Races"]

def schedule(request):
    season = "2026"
    races = cache.get_or_set(
        f"f1_schedule_{season}",
        lambda: fetch_schedule(season),
        timeout=60 * 60 * 6,  
    )
    return render(request, "app/schedule.html", {"races": races, "season": season})
from django.shortcuts import render, redirect
import requests
from django.core.cache import cache
from datetime import datetime, timedelta, timezone

JOLPICA_URL = "https://api.jolpi.ca/ergast/f1/{season}.json"
HEADERS = {"User-Agent": "my-f1-tracker/0.1 (your-email@example.com)"}
SEASON = "2026"

def home(request):
    return render(home, 'app/home.html')

def standings(request):
    return render(standings, 'app/standings.html', {"season": SEASON})

def live(request):
    return render(live, 'app/live.html')

def drivers(request):
    return render(drivers, 'app/drivers.html')

def fetch_schedule(season):
    resp = requests.get(JOLPICA_URL.format(season=season), headers=HEADERS, timeout=10)
    resp.raise_for_status()
    return resp.json()["MRData"]["RaceTable"]["Races"]

def schedule(request):
    races = cache.get_or_set(
        f"f1_schedule_{SEASON}",
        lambda: fetch_schedule(SEASON),
        timeout = 60 * 60 * 6,  
    )
    return render(request, "app/schedule.html", {"races": races, "season": SEASON})
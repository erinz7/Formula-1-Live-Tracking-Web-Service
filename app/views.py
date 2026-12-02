from django.shortcuts import render, redirect
import requests
from django.core.cache import cache
from datetime import datetime, timedelta, timezone
from app.forms import JoinForm, LoginForm
from django.contrib.auth import authenticate, login, logout
from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from app.models import Profile

from .api import get_drivers, get_championship_standings

JOLPICA_URL = "https://api.jolpi.ca/ergast/f1/{season}.json"
HEADERS = {"User-Agent": "my-f1-tracker/0.1 (your-email@example.com)"}
SEASON = "2026"

def home(request):
    return render(home, 'app/home.html')

def join(request):
    form = JoinForm()
    return render(request, 'app/join.html', {'join_form': form})

def login(request):
    form = LoginForm()
    return render(request, 'app/login.html', {'login_form': form})

@login_required(login_url='/login/')
def account(request):
    return render(account, 'app/account.html')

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
    return render(request, "app/schedule.html", {
        "races": races, 
        "season": SEASON
        })



def drivers(request):
    drivers = get_drivers(9839)
    
    teams = {}
    for driver in drivers:
        team = driver['team_name']
        if team not in teams:
                teams[team] = {
                    'color': driver['team_colour'],
                    'drivers': []
                }
        teams[team]['drivers'].append(driver)
    return render(request, 'app/drivers.html', {
        'teams': teams
    })
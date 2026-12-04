from django.shortcuts import render, redirect
import requests
from django.core.cache import cache
from datetime import datetime, timedelta, timezone
from app.forms import JoinForm, LoginForm
from django.contrib.auth import authenticate, login, logout
from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from app.models import Profile
from django.http import Http404
from .api import (get_drivers, get_championship_standings, fetch_circuit_images,
                  get_sessions, get_session, find_live_session, find_next_session,
                  find_last_session, get_live_standings, get_schedule_by_day)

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
    # ?session_key=latest (or any past session key) lets you test without a live race
    test_key = request.GET.get('session_key')
    session = None
    is_live = False
    next_session = None
    standings = []
    error = None

    try:
        if test_key:
            session = get_session(test_key)
        else:
            year = datetime.now(timezone.utc).year
            sessions = cache.get_or_set(
                f"openf1_sessions_{year}",
                lambda: get_sessions(year),
                timeout=60 * 10,
            )
            session = find_live_session(sessions)
            is_live = session is not None
            if not is_live:
                session = find_last_session(sessions)
            next_session = find_next_session(sessions)

        if session:
            standings = get_live_standings(session['session_key'])
    except Exception as e:
        error = str(e)

    if next_session:
        next_session = {**next_session,
                        'start': datetime.fromisoformat(next_session['date_start'])}

    return render(request, 'app/live.html', {
        'session': session,
        'is_live': is_live,
        'next_session': next_session,
        'standings': standings,
        'error': error,
    })

def drivers(request):
    return render(drivers, 'app/drivers.html')

def fetch_schedule(season):
    resp = requests.get(JOLPICA_URL.format(season=season), headers=HEADERS, timeout=10)
    resp.raise_for_status()
    return resp.json()["MRData"]["RaceTable"]["Races"]

def schedule(request):
    days = cache.get_or_set(
        f"openf1_schedule_{SEASON}",
        lambda: get_schedule_by_day(SEASON),
        timeout=60 * 60,
    )

    # open on today, or the next race day; fall back to the last one
    today = datetime.now(timezone.utc).date()
    selected = next((d['date'] for d in days if d['date'] >= today),
                    days[-1]['date'] if days else None)

    return render(request, 'app/schedule.html', {
        'days': days,
        'selected': selected,
        'season': SEASON,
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
        'teams': teams,
        'season': SEASON
    })

def driver_detail(request, driver_number):
    drivers = get_drivers(9839)

    driver = next(
        (d for d in drivers if d['driver_number'] == driver_number),
        None
    )

    if driver is None:
        raise Http404("Driver not found")

    return render(request, 'app/driver_detail.html', {
        'driver': driver
    })
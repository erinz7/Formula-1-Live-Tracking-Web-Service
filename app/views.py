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
                  get_session, get_live_standings, get_schedule_by_day,
                  get_race_weekends, split_weekends)

JOLPICA_URL = "https://api.jolpi.ca/ergast/f1/{season}.json"
HEADERS = {"User-Agent": "my-f1-tracker/0.1 (your-email@example.com)"}
SEASON = "2026"

def home(request):
    return render(home, 'app/home.html')
   
def account(request):
    return render(request, 'app/account.html')

def join(request):
    if request.method == 'POST':
        join_form = JoinForm(request.POST)
        if join_form.is_valid():
            user = join_form.save()
            return redirect('account')
    else:
        join_form = JoinForm()
    return render(request, 'app/join.html', {'join_form': join_form})

def login(request):
    if request.method == 'POST':
        login_form = LoginForm(request.POST)
        if login_form.is_valid():
            username = login_form.cleaned_data['username']
            password = login_form.cleaned_data['password']
            user = authenticate(request, username=username, password=password)
            if user is not None:
                auth_login(request, user)
                return redirect('account')
    else:
            login_form = LoginForm()
    return render(request, 'app/login.html', {'login_form': login_form})

@login_required(login_url='/login/')
def account(request):
    return render(account, 'app/account.html')

def standings(request):
    return render(standings, 'app/standings.html', {"season": SEASON})

def live(request):
    session_key = request.GET.get('session_key')
    now = datetime.now(timezone.utc)
    context = {'now': now, 'error': None}

    try:
        if session_key:
            # detail view: timing table for one session
            session = get_session(session_key)
            context['session'] = session
            context['standings'] = get_live_standings(session_key) if session else []
        else:
            # list view: current / upcoming / previous race weekends
            weekends = cache.get_or_set(
                f"openf1_weekends_{now.year}",
                lambda: get_race_weekends(now.year),
                timeout=60 * 10,
            )
            current, upcoming, previous = split_weekends(weekends)
            live_session = None
            if current:
                live_session = next((s for s in current['sessions']
                                     if s['start'] <= now <= s['end']), None)
            context.update({
                'current': current,
                'upcoming': upcoming,
                'previous': previous,
                'live_session': live_session,
            })
    except Exception as e:
        context['error'] = str(e)

    return render(request, 'app/live.html', context)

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
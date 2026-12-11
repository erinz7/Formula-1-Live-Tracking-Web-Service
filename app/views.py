from django.shortcuts import render, redirect
import requests
from django.core.cache import cache
from datetime import datetime, timedelta, timezone
from app.forms import JoinForm, LoginForm
from django.contrib.auth import authenticate, login as auth_login
from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from app.models import Profile
from django.http import Http404
from .api import (get_drivers, get_championship_standings, fetch_circuit_images,
                  get_session, get_live_standings, get_schedule_by_day,
                  get_race_weekends, split_weekends)
from urllib.request import urlopen
from .forms import PreferencesForm
from .models import Preferences, Notification
import json

JOLPICA_URL = "https://api.jolpi.ca/ergast/f1/{season}.json"
HEADERS = {"User-Agent": "my-f1-tracker/0.1 (your-email@example.com)"}
SEASON = "2026"


# Home page
#
def home(request):
    return render(home, 'app/home.html')


# create an account and log user in 
#
def join(request):
    if request.method == 'POST':
        join_form = JoinForm(request.POST)
        if join_form.is_valid():
            user = join_form.save()
            auth_login(request, user)
            return redirect('account')
    else:
        join_form = JoinForm()
    return render(request, 'app/join.html', {'join_form': join_form})

# log in with username and password 
#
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
                login_form.add_error(None, 'Invalid username or password')
    else:
        login_form = LoginForm()
    return render(request, 'app/login.html', {'login_form': login_form})


# returns account page, 
# favorite drivers, notifications, 
@login_required(login_url='login')
def account(request):
    prefs, _ = Preferences.objects.get_or_create(user=request.user)
    drivers, teams = get_choices()

    if request.method == 'POST' and drivers:
        form = PreferencesForm(request.POST, drivers=drivers, teams=teams)
        if form.is_valid():
            prefs.favorite_drivers = form.cleaned_data['favorite_drivers']
            prefs.favorite_teams = form.cleaned_data['favorite_teams']
            prefs.email_notifications = form.cleaned_data['email_notifications']
            prefs.save()
            return redirect('account')
    else:
        form = PreferencesForm(drivers=drivers, teams=teams, initial={
            'favorite_drivers': prefs.favorite_drivers,
            'favorite_teams': prefs.favorite_teams,
            'email_notifications': prefs.email_notifications,
        })

    return render(request, 'app/account.html', {
        'form': form,
        'loaded': bool(drivers),
        'notifications': Notification.objects.filter(user=request.user).order_by('-created')[:10],
    })
    

# live race page: if there is currently a live race, display it, otherwise previous sessions
#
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


# 
#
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


# drivers page
# drivers, teams, links to driver pages 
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

# single driver page
# name, team, number, wins 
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

# results page: race results for a selected season
# 
def results(request):
    available_seasons = list(range(int(SEASON), 1949, -1))
    try:
        selected_season = int(request.GET.get('season', SEASON))
        if selected_season not in available_seasons:
            selected_season = int(SEASON)
    except (TypeError, ValueError):
        selected_season = int(SEASON)

    def get_season_results():
        races_by_round = {}
        offset = 0
        limit = 100  # Jolpica hard cap per request

        while True:
            url = f"https://api.jolpi.ca/ergast/f1/{selected_season}/results.json?limit={limit}&offset={offset}"
            resp = requests.get(url, headers=HEADERS, timeout=10)
            resp.raise_for_status()
            mrdata = resp.json()["MRData"]

            for race in mrdata["RaceTable"]["Races"]:
                rnd = race["round"]
                if rnd not in races_by_round:
                    races_by_round[rnd] = race
                else:
                    races_by_round[rnd]["Results"].extend(race["Results"])

            total = int(mrdata["total"])
            offset += limit
            if offset >= total:
                break

        return list(races_by_round.values())

    error = None
    races = []
    try:
        races = cache.get_or_set(
            f"jolpica_results_{selected_season}_v2",
            get_season_results,
            timeout=60 * 30,
        )
    except Exception as e:
        error = str(e)

    return render(request, 'app/results.html', {
        'races': races,
        'season': selected_season,
        'available_seasons': available_seasons,
        'error': error,
    })


# standings page: driver and constructor standings for a selected season
#
def standings(request):
    available_seasons = list(range(int(SEASON), 1949, -1))
    try:
        selected_season = int(request.GET.get('season', SEASON))
        if selected_season not in available_seasons:
            selected_season = int(SEASON)
    except (TypeError, ValueError):
        selected_season = int(SEASON)

    def get_season_standings():
        # 1. Drivers Standings
        d_url = f"https://api.jolpi.ca/ergast/f1/{selected_season}/driverstandings.json?limit=100"
        d_resp = requests.get(d_url, headers=HEADERS, timeout=10)
        d_resp.raise_for_status()
        d_lists = d_resp.json()["MRData"]["StandingsTable"]["StandingsLists"]
        driver_standings = d_lists[0]["DriverStandings"] if d_lists else []
        round_num = d_lists[0].get("round") if d_lists else None

        # 2. Constructors Standings (introduced in 1958)
        c_url = f"https://api.jolpi.ca/ergast/f1/{selected_season}/constructorstandings.json?limit=100"
        c_resp = requests.get(c_url, headers=HEADERS, timeout=10)
        c_resp.raise_for_status()
        c_lists = c_resp.json()["MRData"]["StandingsTable"]["StandingsLists"]
        constructor_standings = c_lists[0]["ConstructorStandings"] if c_lists else []

        # Calculate gap to leader for both tables
        if driver_standings:
            leader_pts = float(driver_standings[0]["points"])
            for item in driver_standings:
                diff = leader_pts - float(item["points"])
                item["gap"] = "LEADER" if diff == 0 else f"-{diff:g}"

        if constructor_standings:
            c_leader_pts = float(constructor_standings[0]["points"])
            for item in constructor_standings:
                diff = c_leader_pts - float(item["points"])
                item["gap"] = "LEADER" if diff == 0 else f"-{diff:g}"

        return {
            "drivers": driver_standings,
            "constructors": constructor_standings,
            "round": round_num,
        }

    error = None
    data = {"drivers": [], "constructors": [], "round": None}
    try:
        data = cache.get_or_set(
            f"jolpica_standings_{selected_season}_v1",
            get_season_standings,
            timeout=60 * 30,
        )
    except Exception as e:
        error = str(e)

    return render(request, 'app/standings.html', {
        'driver_standings': data["drivers"],
        'constructor_standings': data["constructors"],
        'round': data["round"],
        'season': selected_season,
        'available_seasons': available_seasons,
        'error': error,
    })

# helper function for driver and team choices on the account page 
#
def get_choices():
    try:
        url = 'https://api.openf1.org/v1/drivers?session_key=latest'
        with urlopen(url, timeout=10) as response:
            data = json.load(response)
        drivers = [(str(d['driver_number']), d['full_name']) for d in data]
        teams = sorted({d['team_name'] for d in data if d['team_name']})
        return drivers, [(t, t) for t in teams]
    except (OSError, ValueError, KeyError, TypeError):
        return [], []
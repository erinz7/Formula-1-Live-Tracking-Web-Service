import logging
from datetime import datetime, timezone

import requests

from django.contrib.auth import authenticate, login as auth_login
from django.contrib.auth.decorators import login_required
from django.core.cache import cache
from django.http import Http404
from django.shortcuts import redirect, render

from .openAPI import get_drivers, get_live_standings, get_race_weekends, get_session, split_weekends
from .forms import JoinForm, LoginForm, PreferencesForm
from .jolpicaAPI import (
    annotate_weekends,
    find_driver_id,
    get_circuit_detail,
    get_driver_career,
    get_season_drivers,
    get_season_races,
    get_season_results,
    get_season_standings,
)

from .models import Notification, Preferences

import logging
from django.urls import NoReverseMatch, reverse
from .jolpicaAPI import annotate_weekends, get_latest_race, get_season_races, get_season_standings

logger = logging.getLogger(__name__)
log = logging.getLogger(__name__)

SEASON = "2026"
FIRST_SEASON = 1950
DRIVERS_SESSION_KEY = 9839  # OpenF1 session the driver list is read from
OPENF1_DRIVERS_URL = "https://api.openf1.org/v1/drivers?session_key=latest"
HOME_SEASON = "2026"

HOUR = 60 * 60
DAY = 24 * HOUR

JOLPICA_ERRORS = (requests.RequestException, KeyError, ValueError)

# Home page
#
def _page_links():
    """URLs for the home page's shortcut links; a page whose route isn't named is left out."""
    links = {}
    for name in ('live', 'schedule', 'standings', 'results', 'account'):
        try:
            links[name] = reverse(name)
        except NoReverseMatch:
            pass
    return links


def home(request):
    """Landing page: next race countdown, latest result and a standings snapshot."""
    context = {'season': HOME_SEASON, 'links': _page_links()}

    weekends = []
    try:
        races = cache.get_or_set(
            f"home_schedule_{HOME_SEASON}",
            lambda: get_season_races(HOME_SEASON),
            timeout=6 * 3600,
        )
        weekends = annotate_weekends(races)  # not cached, so "next" stays current
    except JOLPICA_ERRORS:
        log.exception("Could not load the %s schedule", HOME_SEASON)
        context['schedule_error'] = True
    context.update({
        'next_race': next((w for w in weekends if w['status'] == 'next'), None),
        'season_over': bool(weekends) and not any(w['status'] == 'next' for w in weekends),
        'rounds_done': sum(1 for w in weekends if w['status'] == 'past'),
        'rounds_total': len(weekends),
    })

    try:
        standings = cache.get_or_set(
            f"jolpica_standings_{HOME_SEASON}_v1",
            lambda: get_season_standings(HOME_SEASON),
            timeout=30 * 60,
        )
        context['top_drivers'] = standings['drivers'][:5]
        context['top_teams'] = standings['constructors'][:3]
        context['standings_round'] = standings['round']
        if context['season_over'] and standings['drivers']:
            context['champion'] = standings['drivers'][0]
    except JOLPICA_ERRORS:
        log.exception("Could not load %s standings for the home page", HOME_SEASON)
        context['standings_error'] = True

    try:
        context['latest'] = cache.get_or_set(
            f"home_latest_race_{HOME_SEASON}",
            lambda: get_latest_race(HOME_SEASON),
            timeout=30 * 60,
        )
    except JOLPICA_ERRORS:
        log.exception("Could not load the latest %s race", HOME_SEASON)
        context['latest_error'] = True

    return render(request, 'app/home.html', context)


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


def _weekends():
    """This season's race weekends, marked past / next / upcoming."""
    races = cache.get_or_set(
        f"jolpica_schedule_{SEASON}",
        lambda: get_season_races(SEASON),
        timeout=6 * HOUR,
    )
    return annotate_weekends(races)  # not cached, so "next" stays current


def _is_season_over(weekends):
    return bool(weekends) and not any(w['status'] == 'next' for w in weekends)

def schedule(request):
    """Race weekends in calendar order, each linking to its circuit page."""
    error = None
    weekends = []
    try:
        weekends = _weekends()
    except JOLPICA_ERRORS:
        logger.exception("Could not load the %s schedule", SEASON)
        error = "Couldn't load the schedule right now. Try again in a minute."

    return render(request, 'app/schedule.html', {
        'weekends': weekends,
        'season': SEASON,
        'season_over': _is_season_over(weekends),
        'error': error,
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

def circuit_detail(request, circuit_id):
    """Circuit page: location map, fastest laps and past winners."""
    error = None
    circuit = None
    try:
        circuit = cache.get_or_set(
            f"jolpica_circuit_{circuit_id}",
            lambda: get_circuit_detail(circuit_id),
            timeout=DAY,
        )
    except JOLPICA_ERRORS:
        logger.exception("Could not load circuit %s", circuit_id)
        error = "Couldn't load circuit data right now. Try again in a minute."

    if circuit is None and error is None:
        raise Http404("Circuit not found")

    return render(request, 'app/circuit_detail.html', {
        'circuit': circuit,
        'error': error,
    })

def _jolpica_driver_id(driver):
    for season in (int(SEASON), int(SEASON) - 1, int(SEASON) - 2):
        grid = cache.get_or_set(
            f"jolpica_drivers_{season}",
            lambda season=season: get_season_drivers(season),
            timeout=DAY,
        )
        driver_id = find_driver_id(grid, driver.get('name_acronym'), driver.get('last_name'))
        if driver_id:
            return driver_id
    return None

# single driver page
# name, team, number, wins 
def driver_detail(request, driver_number):
    driver = next(
        (d for d in get_drivers(DRIVERS_SESSION_KEY) if d['driver_number'] == driver_number),
        None,
    )
    if driver is None:
        raise Http404("Driver not found")

    career = None
    try:
        driver_id = _jolpica_driver_id(driver)
        if driver_id:
            try:
                season_over = _is_season_over(_weekends())
            except JOLPICA_ERRORS:
                season_over = False  # unknown: don't count a title for the ongoing season
            career = cache.get_or_set(
                f"jolpica_career_{driver_id}_{SEASON}_{int(season_over)}",
                lambda: get_driver_career(driver_id, None if season_over else int(SEASON)),
                timeout=6 * HOUR,
            )
    except JOLPICA_ERRORS:
        logger.exception("Could not load career stats for driver %s", driver_number)

    return render(request, 'app/driver_detail.html', {'driver': driver, 'career': career})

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
    """Driver and constructor standings for a chosen season (?season=)."""
    season, available_seasons = _selected_season(request)
    data = {'drivers': [], 'constructors': [], 'round': None}
    error = None
    try:
        data = cache.get_or_set(
            f"jolpica_standings_{season}_v1",
            lambda: get_season_standings(season),
            timeout=30 * 60,
        )
    except JOLPICA_ERRORS:
        logger.exception("Could not load %s standings", season)
        error = "Couldn't load standings right now. Try again in a minute."

    return render(request, 'app/standings.html', {
        'driver_standings': data['drivers'],
        'constructor_standings': data['constructors'],
        'round': data['round'],
        'season': season,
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

def _selected_season(request):
    """Season from ?season=, falling back to the current one. Returns (selected, available)."""
    available = list(range(int(SEASON), FIRST_SEASON - 1, -1))
    try:
        selected = int(request.GET.get('season', SEASON))
    except (TypeError, ValueError):
        selected = int(SEASON)
    if selected not in available:
        selected = int(SEASON)
    return selected, available
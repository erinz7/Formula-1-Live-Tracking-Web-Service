import logging
from datetime import datetime, timezone

import requests

from django.contrib.auth import authenticate, login as auth_login
from django.contrib.auth.decorators import login_required
from django.core.cache import cache
from django.http import Http404
from django.shortcuts import redirect, render

from .openAPI import (
    get_drivers,
    get_flags_by_date,
    get_live_standings,
    get_race_weekends,
    get_session,
    split_weekends,
)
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
from .jolpicaAPI import annotate_weekends, get_latest_race, get_season_races, get_season_standings, get_season_results, get_season_standings

import time
from datetime import datetime, timezone
from django.http import JsonResponse

logger = logging.getLogger(__name__)
log = logging.getLogger(__name__)

FIRST_SEASON = 1950
SEASON = "2026"
FIRST_SEASON = 1950
DRIVERS_SESSION_KEY = 9839  # OpenF1 session the driver list is read from
OPENF1_DRIVERS_URL = "https://api.openf1.org/v1/drivers?session_key=latest"
HOME_SEASON = "2026"
OPENF1_URL = "https://api.openf1.org/v1"
TIMEOUT = 90  # a whole race of interval data is a big download
RACE_SESSIONS = ("Race", "Sprint")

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

# helper function for driver and team choices on the account page 
#
def get_choices():
    """(driver, team) choices for the preferences form, from the latest OpenF1 session."""
    try:
        resp = requests.get("https://api.openf1.org/v1/drivers?session_key=latest", timeout=10)
        resp.raise_for_status()
        data = resp.json()
        drivers = [(str(d['driver_number']), d['full_name']) for d in data]
        teams = sorted({d['team_name'] for d in data if d['team_name']})
        return drivers, [(t, t) for t in teams]
    except (requests.RequestException, ValueError, KeyError, TypeError):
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

def _season_choice(request):
    """Season from ?season=, falling back to the current one. Returns (selected, available)."""
    available = list(range(int(HOME_SEASON), FIRST_SEASON - 1, -1))
    try:
        selected = int(request.GET.get('season', HOME_SEASON))
    except (TypeError, ValueError):
        selected = int(HOME_SEASON)
    if selected not in available:
        selected = int(HOME_SEASON)
    return selected, available


def results(request):
    """Race results for a chosen season (?season=)."""
    season, available_seasons = _season_choice(request)
    races = []
    error = None
    try:
        races = cache.get_or_set(
            f"jolpica_results_{season}_v2",
            lambda: get_season_results(season),
            timeout=30 * 60,
        )
    except JOLPICA_ERRORS:
        log.exception("Could not load %s results", season)
        error = "Couldn't load results right now. Try again in a minute."

    try:
        flags = cache.get_or_set(
            f"openf1_flags_{season}",
            lambda: get_flags_by_date(season),
            timeout=DAY,
        )
    except JOLPICA_ERRORS:
        log.exception("Could not load %s flags", season)
        flags = {}
    for race in races:
        race['flag'] = flags.get(race.get('date'))

    return render(request, 'app/results.html', {
        'races': races,
        'season': season,
        'available_seasons': available_seasons,
        'error': error,
    })


def standings(request):
    """Driver and constructor standings for a chosen season (?season=)."""
    season, available_seasons = _season_choice(request)
    data = {'drivers': [], 'constructors': [], 'round': None}
    error = None
    try:
        data = cache.get_or_set(
            f"jolpica_standings_{season}_v1",
            lambda: get_season_standings(season),
            timeout=30 * 60,
        )
    except JOLPICA_ERRORS:
        log.exception("Could not load %s standings", season)
        error = "Couldn't load standings right now. Try again in a minute."

    return render(request, 'app/standings.html', {
        'driver_standings': data['drivers'],
        'constructor_standings': data['constructors'],
        'round': data['round'],
        'season': season,
        'available_seasons': available_seasons,
        'error': error,
    })

def _fetch(endpoint, **params):
    """GET one OpenF1 endpoint as a list of rows. Retries when rate limited."""
    for attempt in range(3):
        resp = requests.get(f"{OPENF1_URL}/{endpoint}", params=params, timeout=TIMEOUT)
        if resp.status_code == 404:
            return []  # OpenF1 answers 404 when a query matches nothing
        if resp.status_code != 429 or attempt == 2:
            break
        time.sleep(2 * (attempt + 1))
    resp.raise_for_status()
    data = resp.json()
    return data if isinstance(data, list) else []


def _when(value):
    """Parse an OpenF1 timestamp into an aware datetime, or None."""
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def _gap(value):
    """A gap as seconds (float), text such as '+1 LAP', or None."""
    if isinstance(value, (int, float)):
        return round(float(value), 3)
    if isinstance(value, str) and value.strip():
        try:
            return round(float(value), 3)
        except ValueError:
            return value.strip()
    return None


def _by_driver(rows):
    grouped = {}
    for row in rows:
        grouped.setdefault(str(row.get("driver_number")), []).append(row)
    return grouped


def _color(value):
    value = (value or "").strip().lstrip("#")
    return value if len(value) == 6 else "888888"


def _track_status(events):
    """Track state over time as [[seconds, code]], code one of green/yellow/red/sc/vsc/chequered."""
    timeline = []
    current = None
    for offset, category, flag, scope, message in events:
        category, flag, scope, message = (x.upper() for x in (category, flag, scope, message))
        code = None
        if category == "SAFETYCAR":
            if "DEPLOYED" in message:
                code = "vsc" if "VIRTUAL" in message else "sc"
        elif category == "FLAG":
            if flag == "CHEQUERED":
                code = "chequered"
            elif scope == "TRACK":  # sector flags don't change the whole track
                code = {"GREEN": "green", "CLEAR": "green", "YELLOW": "yellow",
                        "DOUBLE YELLOW": "yellow", "RED": "red"}.get(flag)
        if code and code != current:
            timeline.append([offset, code])
            current = code
    return timeline


def build_replay(session, drivers, positions, intervals, laps, stints, race_control=(), now=None):
    """Shrink raw OpenF1 rows into the arrays the replay page plays back.

    Every time is a number of seconds since the session started. Rows are only
    kept when something changed, so the payload stays small.
    """
    now = now or datetime.now(timezone.utc)
    t0 = _when(session.get("date_start"))
    if t0 is None:
        stamps = [_when(r.get("date")) for r in positions]
        stamps = [s for s in stamps if s]
        if not stamps:
            return None
        t0 = min(stamps)
    t1 = _when(session.get("date_end"))

    def off(dt):
        return round((dt - t0).total_seconds(), 1)

    seen = []  # every offset used, to size the timeline

    pos = {}
    for number, rows in _by_driver(positions).items():
        items = sorted(((_when(r.get("date")), r.get("position")) for r in rows if r.get("position") is not None),
                       key=lambda x: x[0] or t0)
        out, last = [], None
        for when, place in items:
            if when is None or place == last:
                continue
            out.append([off(when), int(place)])
            last = place
        if out:
            pos[number] = out
            seen.append(out[-1][0])

    gaps = {}
    for number, rows in _by_driver(intervals).items():
        items = sorted(((_when(r.get("date")), _gap(r.get("gap_to_leader")), _gap(r.get("interval"))) for r in rows),
                       key=lambda x: x[0] or t0)
        out, last = [], None
        for when, to_leader, interval in items:
            if when is None or (to_leader, interval) == last:
                continue
            out.append([off(when), to_leader, interval])
            last = (to_leader, interval)
        if out:
            gaps[number] = out
            seen.append(out[-1][0])

    lap_rows = {}
    total_laps = 0
    first_lap_starts = []
    for number, rows in _by_driver(laps).items():
        out = []
        for r in sorted(rows, key=lambda r: r.get("lap_number") or 0):
            start = _when(r.get("date_start"))
            if start is None or r.get("lap_number") is None:
                continue
            duration = r.get("lap_duration")
            out.append([int(r["lap_number"]), off(start),
                        round(float(duration), 3) if isinstance(duration, (int, float)) else None])
            total_laps = max(total_laps, int(r["lap_number"]))
            if int(r["lap_number"]) == 1:
                first_lap_starts.append(off(start))
        if out:
            lap_rows[number] = out
            seen.append(out[-1][1])

    stint_rows = {}
    for number, rows in _by_driver(stints).items():
        out = [[r.get("lap_start"), r.get("lap_end"), (r.get("compound") or "").upper() or None]
               for r in sorted(rows, key=lambda r: r.get("stint_number") or 0)]
        if out:
            stint_rows[number] = out

    control = []
    events = []
    for r in sorted(race_control, key=lambda r: _when(r.get("date")) or t0):
        when = _when(r.get("date"))
        if when is None:
            continue
        offset = off(when)
        control.append([offset, r.get("category") or "", (r.get("flag") or "").upper(),
                        r.get("message") or "", r.get("lap_number")])
        events.append((offset, r.get("category") or "", r.get("flag") or "", r.get("scope") or "",
                       r.get("message") or ""))
        seen.append(offset)

    people = []
    for d in sorted(drivers, key=lambda d: d.get("driver_number") or 0):
        number = str(d.get("driver_number"))
        if number in pos or number in lap_rows:
            people.append({
                "n": number,
                "code": d.get("name_acronym") or number,
                "name": d.get("full_name") or d.get("last_name") or number,
                "team": d.get("team_name") or "",
                "color": _color(d.get("team_colour")),
            })

    is_race = session.get("session_name") in RACE_SESSIONS
    duration = max([off(t1) if t1 else 0] + seen)
    return {
        "session": {
            "name": session.get("session_name") or "",
            "country": session.get("country_name") or "",
            "circuit": session.get("circuit_short_name") or "",
        },
        "finished": bool(t1 and t1 <= now),
        "is_race": is_race,
        "has_gaps": bool(gaps),
        "duration": int(duration) + 1,
        "start_at": max(0, int(min(first_lap_starts) - 3)) if (is_race and first_lap_starts) else 0,
        "total_laps": total_laps if is_race and total_laps else None,
        "drivers": people,
        "pos": pos,
        "gaps": gaps,
        "laps": lap_rows,
        "stints": stint_rows,
        "control": control,
        "status": _track_status(events),
    }


def get_replay(session_key):
    """Download one session from OpenF1 and build its replay data (None if it has no timing)."""
    sessions = _fetch("sessions", session_key=session_key)
    if not sessions:
        return None
    return build_replay(
        sessions[0],
        _fetch("drivers", session_key=session_key),
        _fetch("position", session_key=session_key),
        _fetch("intervals", session_key=session_key),
        _fetch("laps", session_key=session_key),
        _fetch("stints", session_key=session_key),
        _fetch("race_control", session_key=session_key),
    )


def replay_data(request, session_key):
    """JSON timing data for replaying a session. Finished sessions are cached for a week."""
    key = f"replay_{session_key}_v2"
    data = cache.get(key)
    if data is None:
        try:
            data = get_replay(session_key)
        except requests.RequestException:
            log.exception("Could not load replay data for session %s", session_key)
            return JsonResponse({"error": "Couldn't load timing data right now."}, status=502)
        if data is None:
            return JsonResponse({"drivers": [], "message": "No timing data for this session yet."})
        cache.set(key, data, 7 * 24 * 3600 if data["finished"] else 60)
    return JsonResponse(data)


def build_driver_path(session, rows, step=1.0):
    """One driver's track positions, thinned to about one point per `step` seconds.

    Returns {"t": [seconds since session start], "x": [...], "y": [...]}.
    """
    items = [(_when(r.get("date")), r.get("x"), r.get("y"), r.get("z")) for r in rows]
    # the feed sends zeros when it has no fix on the car
    items = [i for i in items if i[0] is not None and i[1] is not None and i[2] is not None
             and not (i[1] == 0 and i[2] == 0 and not i[3])]
    items.sort(key=lambda i: i[0])
    t0 = _when(session.get("date_start")) or (items[0][0] if items else None)
    path = {"t": [], "x": [], "y": []}
    last = None
    for when, x, y, z in items:
        offset = (when - t0).total_seconds()
        if last is not None and offset - last < step:
            continue
        path["t"].append(round(offset, 1))
        path["x"].append(int(x))
        path["y"].append(int(y))
        last = offset
    return path


def _session(session_key):
    """The OpenF1 session row (cached), or None."""
    return cache.get_or_set(
        f"replay_session_{session_key}",
        lambda: (_fetch("sessions", session_key=session_key) or [None])[0],
        timeout=6 * 3600,
    )


def replay_map(request, session_key, driver_number):
    """JSON track positions for one driver, for the replay's track map."""
    key = f"replay_map_{session_key}_{driver_number}_v1"
    path = cache.get(key)
    if path is None:
        try:
            session = _session(session_key)
            if session is None:
                return JsonResponse({"t": [], "x": [], "y": []})
            rows = _fetch("location", session_key=session_key, driver_number=driver_number)
            path = build_driver_path(session, rows)
        except requests.RequestException:
            log.exception("Could not load track data for session %s driver %s", session_key, driver_number)
            return JsonResponse({"error": "Couldn't load track data right now."}, status=502)
        end = _when(session.get("date_end"))
        finished = bool(end and end <= datetime.now(timezone.utc))
        cache.set(key, path, 7 * 24 * 3600 if finished else 60)
    return JsonResponse(path)
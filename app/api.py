from urllib.request import urlopen
from datetime import datetime, timezone, timedelta
import json
import requests

BASE_URL = 'https://api.openf1.org/v1'


def get_api_data(endpoint):
    url = f'{BASE_URL}/{endpoint}'

    response = urlopen(url)
    data = json.loads(response.read().decode('utf-8'))

    return data

def get_drivers(session_key):
    drivers = get_api_data(f'drivers?session_key={session_key}')
    for driver in drivers:
        driver['full_name'] = driver['full_name'].title()
    return drivers


def get_championship_standings(session_key):
    return get_api_data(f'championship_drivers?session_key={session_key}')


def get_race_results(session_key):
    return get_api_data(f'session_result?session_key={session_key}')

def fetch_circuit_images(season):
    resp = requests.get(
        f"https://api.openf1.org/v1/meetings?year={season}",
        timeout=10
    )
    resp.raise_for_status()
    meetings = resp.json()
    circuit_images = {}
    for meeting in meetings:
        circuit_images[meeting["meeting_name"]] = meeting["circuit_image"]
    return circuit_images


# ---------- Sessions / Live ----------

def get_sessions(year):
    return get_api_data(f'sessions?year={year}')


def get_session(session_key):
    sessions = get_api_data(f'sessions?session_key={session_key}')
    return sessions[0] if sessions else None


def _is_real_session(s):
    # skip cancelled sessions and pre-season testing ("Day 1", "Day 2", ...)
    return not s.get('is_cancelled') and not s['session_name'].startswith('Day ')


def find_live_session(sessions):
    now = datetime.now(timezone.utc)
    for s in sessions:
        if not _is_real_session(s):
            continue
        start = datetime.fromisoformat(s['date_start'])
        end = datetime.fromisoformat(s['date_end'])
        if start <= now <= end:
            return s
    return None


def find_next_session(sessions):
    now = datetime.now(timezone.utc)
    upcoming = [s for s in sessions
                if _is_real_session(s) and datetime.fromisoformat(s['date_start']) > now]
    return min(upcoming, key=lambda s: s['date_start'], default=None)


def find_last_session(sessions):
    now = datetime.now(timezone.utc)
    finished = [s for s in sessions
                if _is_real_session(s) and datetime.fromisoformat(s['date_end']) < now]
    return max(finished, key=lambda s: s['date_end'], default=None)


def get_live_standings(session_key):
    positions = get_api_data(f'position?session_key={session_key}')
    drivers = {d['driver_number']: d for d in get_drivers(session_key)}

    # position updates arrive over time; keep each driver's most recent one
    latest = {}
    for p in sorted(positions, key=lambda p: p['date']):
        latest[p['driver_number']] = p['position']

    standings = []
    for number, position in sorted(latest.items(), key=lambda item: item[1]):
        driver = drivers.get(number, {})
        standings.append({
            'position': position,
            'driver_number': number,
            'name': driver.get('full_name', f'#{number}'),
            'team': driver.get('team_name', ''),
        })
    return standings


# ---------- Schedule ----------

def get_meetings(year):
    return get_api_data(f'meetings?year={year}')


def _parse_offset(offset):
    # OpenF1 gives offsets like "04:00:00" or "-08:00:00"
    sign = -1 if offset.startswith('-') else 1
    hours, minutes, seconds = offset.lstrip('+-').split(':')
    return sign * timedelta(hours=int(hours), minutes=int(minutes), seconds=int(seconds))


def get_schedule_by_day(year):
    meetings = {m['meeting_key']: m for m in get_meetings(year)}
    days = {}

    for s in get_sessions(year):
        if not _is_real_session(s):
            continue

        start_utc = datetime.fromisoformat(s['date_start'])
        local_start = start_utc + _parse_offset(s.get('gmt_offset') or '00:00:00')
        meeting = meetings.get(s['meeting_key'], {})
        official = meeting.get('meeting_official_name')

        days.setdefault(local_start.date(), []).append({
            'meeting_name': official.title() if official else meeting.get('meeting_name', ''),
            'session_name': s['session_name'],
            'circuit': s.get('circuit_short_name', ''),
            'location': s.get('location', ''),
            'local_time': local_start.strftime('%H:%M'),
            'start_utc': s['date_start'],
        })

    return [
        {'date': day, 'sessions': sorted(sessions, key=lambda x: x['start_utc'])}
        for day, sessions in sorted(days.items())
    ]


# ---------- Race weekends (Live page) ----------

def get_race_weekends(year):
    meetings = {m['meeting_key']: m for m in get_meetings(year)}
    weekends = {}

    for s in get_sessions(year):
        if not _is_real_session(s):
            continue

        start = datetime.fromisoformat(s['date_start'])
        end = datetime.fromisoformat(s['date_end'])
        offset = _parse_offset(s.get('gmt_offset') or '00:00:00')
        meeting = meetings.get(s['meeting_key'], {})

        weekend = weekends.setdefault(s['meeting_key'], {
            'meeting_key': s['meeting_key'],
            'name': meeting.get('meeting_name', s.get('location', '')),
            'location': s.get('location', ''),
            'circuit': s.get('circuit_short_name', ''),
            'sessions': [],
        })
        weekend['sessions'].append({
            'session_key': s['session_key'],
            'session_name': s['session_name'],
            'start': start,
            'end': end,
            # naive datetime in track-local time, so templates show it as-is
            'local_start': (start + offset).replace(tzinfo=None),
        })

    ordered = sorted(weekends.values(),
                     key=lambda w: min(x['start'] for x in w['sessions']))

    for round_number, weekend in enumerate(ordered, start=1):
        weekend['sessions'].sort(key=lambda x: x['start'])
        weekend['round'] = round_number
        weekend['start'] = weekend['sessions'][0]['start']
        weekend['end'] = weekend['sessions'][-1]['end']
        weekend['first_day'] = weekend['sessions'][0]['local_start']
        weekend['last_day'] = weekend['sessions'][-1]['local_start']

    return ordered


def split_weekends(weekends):
    now = datetime.now(timezone.utc)
    current = next((w for w in weekends if w['start'] <= now <= w['end']), None)
    upcoming = [w for w in weekends if w['start'] > now]
    previous = [w for w in weekends if w['end'] < now][::-1]  # most recent first
    return current, upcoming, previous
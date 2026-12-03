from urllib.request import urlopen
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
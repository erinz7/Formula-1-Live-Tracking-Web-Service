from urllib.request import urlopen
import json

BASE_URL = 'https://api.openf1.org/v1'


def get_api_data(endpoint):
    url = f'{BASE_URL}/{endpoint}'

    response = urlopen(url)
    data = json.loads(response.read().decode('utf-8'))

    return data

def get_drivers(session_key):
    return get_api_data(f'drivers?session_key={session_key}')


def get_championship_standings(session_key):
    return get_api_data(f'championship_drivers?session_key={session_key}')


def get_race_results(session_key):
    return get_api_data(f'session_result?session_key={session_key}')
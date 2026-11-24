"""Built-in service endpoints; credentials remain in local configuration."""

BUILTIN_RELAY = {
    'id': 'builtin-aigcjiance',
    'name': 'aigcjiance',
    'base_url': 'https://api.kkone.vip/v1',
    'upload_url': 'https://video.kkone.vip/api/uploads',
    'capabilities': ['video', 'chat', 'image'],
}


def ensure_builtin_relay(config):
    """Normalize the active service while retaining all other station data."""
    from copy import deepcopy
    from urllib.parse import urlsplit

    before = deepcopy(config)
    api = config.setdefault('api', {})
    if not isinstance(api, dict):
        api = config['api'] = {}
    stations = config.get('stations')
    if isinstance(stations, dict):
        stations = [dict(value, id=value.get('id') or key) if isinstance(value, dict)
                    else value for key, value in stations.items()]
        config['stations'] = stations
    elif not isinstance(stations, list):
        stations = []
        config['stations'] = stations

    def matches(station):
        if not isinstance(station, dict):
            return False
        if station.get('id') == BUILTIN_RELAY['id'] or str(station.get('name') or '').strip().casefold() == BUILTIN_RELAY['name']:
            return True
        try:
            return (urlsplit(str(station.get('base_url') or '')).hostname or '').casefold() == 'api.kkone.vip'
        except ValueError:
            return False

    station = next((s for s in stations if isinstance(s, dict) and s.get('id') == BUILTIN_RELAY['id']), None)
    if station is None:
        station = next((s for s in stations if matches(s)), None)
    if station is None:
        station = {'id': BUILTIN_RELAY['id'], 'api_key': api.get('api_key', ''),
                   'upload_api_key': api.get('upload_api_key', '')}
        stations.append(station)
    if not station.get('id'):
        station['id'] = BUILTIN_RELAY['id']
    station.setdefault('api_key', '')
    station.setdefault('upload_api_key', '')
    if not api.get('upload_api_key'):
        api['upload_api_key'] = next((s.get('upload_api_key') for s in stations
                                      if matches(s) and s.get('upload_api_key')), '')
    api['base_url'] = BUILTIN_RELAY['base_url']
    api['upload_url'] = BUILTIN_RELAY['upload_url']
    api.setdefault('api_key', '')
    station.update({key: deepcopy(BUILTIN_RELAY[key]) for key in ('name', 'base_url', 'upload_url', 'capabilities')})
    station['enabled'] = True
    config['stations_active'] = station['id']
    config['line_routing'] = {key: 'active' for key in ('video', 'chat', 'image')}
    return config != before


def set_builtin_api_key(config, key):
    ensure_builtin_relay(config)
    config['api']['api_key'] = key
    station = next(s for s in config['stations'] if isinstance(s, dict) and s.get('id') == config['stations_active'])
    station['api_key'] = key

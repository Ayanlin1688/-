"""Offline migration coverage for local built-in service configuration."""
import copy
import json
import tempfile
import unittest
from pathlib import Path

from core.builtin_relay import BUILTIN_RELAY, ensure_builtin_relay
from core.config_manager import ConfigManager
from core.line_routing import resolve_line


class BuiltinRelayMigrationTests(unittest.TestCase):
    def load(self, raw):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        path = Path(directory.name) / 'config.json'
        path.write_text(json.dumps(raw), encoding='utf-8')
        manager = ConfigManager(path)
        return manager, manager.load_config()

    def assert_builtin(self, config):
        self.assertEqual(config['api']['base_url'], BUILTIN_RELAY['base_url'])
        self.assertEqual(config['api']['upload_url'], BUILTIN_RELAY['upload_url'])
        self.assertEqual(config['line_routing'], dict(video='active', chat='active', image='active'))
        builtin = next(s for s in config['stations'] if s['id'] == config['stations_active'])
        for name in ('name', 'base_url', 'upload_url', 'capabilities'):
            self.assertEqual(builtin[name], BUILTIN_RELAY[name])
        self.assertTrue(builtin['enabled'])
        for capability in ('video', 'chat', 'image'):
            line = resolve_line(config, capability)
            self.assertEqual(line['base_url'], BUILTIN_RELAY['base_url'])
            self.assertEqual(line['upload_url'], BUILTIN_RELAY['upload_url'])
        return builtin

    def test_no_stations_creates_builtin_and_is_idempotent(self):
        manager, config = self.load({'api': {'api_key': 'fixture-key'}})
        station = self.assert_builtin(config)
        self.assertEqual(station['id'], BUILTIN_RELAY['id'])
        self.assertEqual(station['api_key'], 'fixture-key')
        original = copy.deepcopy(config)
        self.assertFalse(ensure_builtin_relay(config))
        self.assertEqual(config, original)
        self.assertEqual(manager.load_config(), original)

    def test_old_builtin_station_token_migrates_without_losing_station_key(self):
        manager, config = self.load({
            'api': {'base_url': 'https://old.invalid', 'api_key': 'fixture-current', 'upload_api_key': ''},
            'stations': [{'id': 'old', 'name': 'aigcjiance', 'base_url': 'https://old.invalid',
                          'api_key': 'fixture-station', 'upload_api_key': 'fixture-upload',
                          'enabled': False}],
        })
        station = self.assert_builtin(config)
        self.assertEqual(station['id'], 'old')
        self.assertEqual(station['api_key'], 'fixture-station')
        self.assertEqual(station['upload_api_key'], 'fixture-upload')
        self.assertEqual(config['api']['api_key'], 'fixture-current')
        self.assertEqual(config['api']['upload_api_key'], 'fixture-upload')
        self.assertEqual(manager.load_config(), config)

    def test_existing_upload_credential_wins_and_other_stations_remain(self):
        other = dict(id='deepseek', name='官方 DeepSeek', enabled=True,
                     base_url='https://api.deepseek.com/v1', api_key='fixture-other')
        _, config = self.load({
            'api': {'api_key': 'fixture-current', 'upload_api_key': 'fixture-local'},
            'stations': [other, dict(id='legacy', name='different', base_url='https://api.kkone.vip/',
                                     api_key='fixture-station', upload_api_key='fixture-station-upload')],
            'stations_active': 'deepseek',
            'line_routing': {'video': 'deepseek', 'chat': 'deepseek', 'image': 'deepseek'},
        })
        station = self.assert_builtin(config)
        self.assertEqual(config['api']['upload_api_key'], 'fixture-local')
        self.assertEqual(station['upload_api_key'], 'fixture-station-upload')
        self.assertIn(other, config['stations'])
        self.assertEqual(config['stations_active'], 'legacy')
        self.assertEqual(resolve_line(config, 'chat')['api_key'], 'fixture-current')

    def test_replacing_key_does_not_overwrite_either_upload_credential(self):
        manager, config = self.load({
            'api': {'api_key': 'fixture-old', 'upload_api_key': 'fixture-local'},
            'stations': [dict(id='old', name='aigcjiance', api_key='fixture-station',
                              upload_api_key='fixture-station-upload')],
        })
        manager.update(('api', 'api_key'), 'fixture-new')
        updated = manager.load_config()
        station = self.assert_builtin(updated)
        self.assertEqual(updated['api']['api_key'], 'fixture-new')
        self.assertEqual(station['api_key'], 'fixture-new')
        self.assertEqual(updated['api']['upload_api_key'], 'fixture-local')
        self.assertEqual(station['upload_api_key'], 'fixture-station-upload')

    def test_station_dictionary_preserves_entries_and_dictionary_key_as_id(self):
        other = dict(id='other', name='other', api_key='fixture-other')
        _, config = self.load({
            'api': {'api_key': 'fixture-current'},
            'stations': {'original': dict(name='aigcjiance', api_key='fixture-station',
                                          upload_api_key='fixture-upload'),
                         'other': other},
        })
        station = self.assert_builtin(config)
        self.assertEqual(station['id'], 'original')
        self.assertEqual(station['api_key'], 'fixture-station')
        self.assertEqual(config['api']['upload_api_key'], 'fixture-upload')
        self.assertIn(other, config['stations'])
        self.assertFalse(ensure_builtin_relay(config))

    def test_station_list_missing_id_gets_builtin_id(self):
        _, config = self.load({
            'api': {'api_key': 'fixture-current'},
            'stations': [dict(name='aigcjiance', api_key='fixture-station',
                              upload_api_key='fixture-upload')],
        })
        station = self.assert_builtin(config)
        self.assertEqual(station['id'], BUILTIN_RELAY['id'])
        self.assertEqual(station['api_key'], 'fixture-station')
        self.assertEqual(config['api']['upload_api_key'], 'fixture-upload')
        self.assertFalse(ensure_builtin_relay(config))

    def test_upload_credential_can_migrate_from_another_matching_station(self):
        second = dict(id='second', name='aigcjiance', api_key='fixture-second',
                      upload_api_key='fixture-upload')
        _, config = self.load({
            'api': {'api_key': 'fixture-current', 'upload_api_key': ''},
            'stations': [dict(id=BUILTIN_RELAY['id'], name='aigcjiance',
                              api_key='fixture-first', upload_api_key=''), second],
        })
        station = self.assert_builtin(config)
        self.assertEqual(station['id'], BUILTIN_RELAY['id'])
        self.assertEqual(station['upload_api_key'], '')
        self.assertEqual(config['api']['upload_api_key'], 'fixture-upload')
        self.assertIn(second, config['stations'])
        self.assertFalse(ensure_builtin_relay(config))


if __name__ == '__main__':
    unittest.main()

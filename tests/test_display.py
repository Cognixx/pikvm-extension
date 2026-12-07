"""Тесты функций подготовки данных для OLED-дисплея."""

import unittest
from unittest.mock import mock_open, patch

import display


class DisplayDataTests(unittest.TestCase):
    """Проверки системных показателей и строк для дисплея."""

    def test_ip4_returns_address_or_placeholder(self):
        with patch(
            'display.sh',
            return_value='2: eth0 inet 192.168.3.8/24 brd 192.168.3.255',
        ):
            self.assertEqual(display.ip4('eth0'), '192.168.3.8')

        with patch('display.sh', return_value=''):
            self.assertEqual(display.ip4('eth0'), '-')

    def test_cpu_temp_converts_millidegrees_to_celsius(self):
        with patch('builtins.open', mock_open(read_data='42000')):
            self.assertEqual(display.cpu_temp(), 42.0)

    def test_mem_used_uses_available_memory(self):
        data = 'MemTotal: 1000 kB\nMemAvailable: 250 kB\n'
        with patch('builtins.open', mock_open(read_data=data)):
            self.assertEqual(display.mem_used(), 75.0)

    def test_uptime_formats_days_and_hours(self):
        with patch('builtins.open', mock_open(read_data='90061.00 0.00')):
            self.assertEqual(display.uptime(), '1d01h')

    def test_wifi_dbm_reads_interface_signal(self):
        data = 'Inter-| sta\n face | quality\nwlan0: 0000 70. -55. 0. 0 0 0 0 0 0\n'
        with patch('builtins.open', mock_open(read_data=data)):
            self.assertEqual(display.wifi_dbm('wlan0'), -55)

    def test_lines_formats_local_status(self):
        with (
            patch('display.cpu_temp', return_value=48.6),
            patch('display.wifi_dbm', return_value=-61),
            patch('display.service_up', return_value=True),
            patch('display.ip4', side_effect=['192.168.3.10', '10.0.0.2']),
            patch('display.mem_used', return_value=62.4),
            patch('display.uptime', return_value='2d03h'),
            patch('builtins.open', mock_open(read_data='0.37 0.22 0.11 1/100 2000')),
        ):
            self.assertEqual(
                display.lines(),
                [
                    'KVMD: UP',
                    'wlan: 192.168.3.10',
                    'vpn:  10.0.0.2',
                    'CPU temp/load: 49°C / 0.37',
                    'RAM:62% Up:2d03h -61dBm',
                ],
            )


class HostLinesTests(unittest.TestCase):
    """Проверки получения, кэширования и резервного отображения Proxmox."""

    def setUp(self):
        self.previous_cache = display._cache.copy()
        display._cache.update(t=0.0, v=['HOST: ?'])

    def tearDown(self):
        display._cache.clear()
        display._cache.update(self.previous_cache)

    def test_formats_proxmox_node_and_vm_status(self):
        status = {
            'cpu': 0.25,
            'loadavg': [0.1, 0.2, 0.3],
            'memory': {'used': 60, 'total': 100},
            'swap': {'used': 5, 'total': 10},
            'uptime': 90000,
        }
        vms = [{'status': 'running'}, {'status': 'stopped'}]
        with (
            patch('display.time.monotonic', return_value=100),
            patch('display.proxmox.node_status', return_value=status),
            patch('display.proxmox.vm_resources', return_value=vms),
        ):
            self.assertEqual(
                display.host_lines(),
                [
                    'HOST: ON, OS ok',
                    'CPU 25% LA 0.1',
                    'RAM 60% SW 50%',
                    'Up 1d01h',
                    'VM: 1/2 run',
                ],
            )

    def test_caches_proxmox_output_for_ten_seconds(self):
        display._cache.update(t=95, v=['cached host status'])
        with (
            patch('display.time.monotonic', return_value=100),
            patch('display.proxmox.node_status') as node_status,
            patch('display.proxmox.vm_resources') as vm_resources,
        ):
            self.assertEqual(display.host_lines(), ['cached host status'])

        node_status.assert_not_called()
        vm_resources.assert_not_called()

    def test_uses_power_led_fallback_when_node_api_is_unavailable(self):
        with (
            patch('display.time.monotonic', return_value=100),
            patch('display.proxmox.node_status', return_value=None),
            patch('display.hoststate.kvmd_power', return_value=True),
            patch('display.proxmox.vm_resources') as vm_resources,
        ):
            self.assertEqual(display.host_lines(), ['HOST: ON, no API!'])

        vm_resources.assert_not_called()

    def test_reports_off_when_node_api_unavailable_and_power_led_is_off(self):
        with (
            patch('display.time.monotonic', return_value=100),
            patch('display.proxmox.node_status', return_value=None),
            patch('display.hoststate.kvmd_power', return_value=False),
        ):
            self.assertEqual(display.host_lines(), ['HOST: OFF'])

    def test_reports_unknown_when_both_status_sources_are_unavailable(self):
        with (
            patch('display.time.monotonic', return_value=100),
            patch('display.proxmox.node_status', return_value=None),
            patch('display.hoststate.kvmd_power', return_value=None),
        ):
            self.assertEqual(display.host_lines(), ['HOST: ?'])


if __name__ == '__main__':
    unittest.main()

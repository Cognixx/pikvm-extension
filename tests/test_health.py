"""Тесты определения состояния хоста для мониторинга."""

import csv
import logging
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import health


class DeriveStateTests(unittest.TestCase):
    """Проверки выбора состояния по сигналам Proxmox и ATX."""

    def test_pve_online_overrides_false_power_led(self):
        state, fail_since = health._derive_state(
            power=False,
            pve_online=True,
            state=None,
            fail_since=None,
            now=100,
            boot_grace=600,
            down_after=120,
        )

        self.assertEqual(state, 'ONLINE')
        self.assertIsNone(fail_since)

    def test_false_power_and_unavailable_pve_means_off(self):
        state, fail_since = health._derive_state(
            power=False,
            pve_online=False,
            state='ONLINE',
            fail_since=90,
            now=100,
            boot_grace=600,
            down_after=120,
        )

        self.assertEqual(state, 'OFF')
        self.assertIsNone(fail_since)

    def test_missing_signals_preserve_previous_state(self):
        state, fail_since = health._derive_state(
            power=None,
            pve_online=False,
            state='ONLINE',
            fail_since=90,
            now=100,
            boot_grace=600,
            down_after=120,
        )

        self.assertEqual(state, 'ONLINE')
        self.assertEqual(fail_since, 90)

    def test_true_power_enters_starting_before_grace_expires(self):
        state, fail_since = health._derive_state(
            power=True,
            pve_online=False,
            state='OFF',
            fail_since=None,
            now=100,
            boot_grace=600,
            down_after=120,
        )

        self.assertEqual(state, 'STARTING')
        self.assertEqual(fail_since, 100)

    def test_down_only_after_down_after_expires(self):
        for now, expected in ((219, 'ONLINE'), (220, 'DOWN')):
            with self.subTest(now=now):
                state, _ = health._derive_state(
                    power=True,
                    pve_online=False,
                    state='ONLINE',
                    fail_since=100,
                    now=now,
                    boot_grace=600,
                    down_after=120,
                )

                self.assertEqual(state, expected)

    def test_starting_host_waits_for_boot_grace(self):
        for now, expected in ((699, 'STARTING'), (700, 'DOWN')):
            with self.subTest(now=now):
                state, _ = health._derive_state(
                    power=True,
                    pve_online=False,
                    state='STARTING',
                    fail_since=100,
                    now=now,
                    boot_grace=600,
                    down_after=120,
                )

                self.assertEqual(state, expected)


class LogEventTests(unittest.TestCase):
    """Проверки записи переходов в CSV-файл."""

    def test_header_is_written_once(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory, 'events.csv')
            with patch.object(health, 'EVENTS_CSV', str(path)):
                health.log_event(None, 'ONLINE', 0.2)
                health.log_event('ONLINE', 'DOWN', 3599.6)
            with path.open(newline='', encoding='utf-8') as file:
                rows = list(csv.reader(file))

        self.assertEqual(rows[0], ['ts', 'from', 'to', 'seconds_in_previous_state'])
        self.assertEqual([row[1:] for row in rows[1:]], [['', 'ONLINE', '0'], ['ONLINE', 'DOWN', '3600']])

    def test_unwritable_file_does_not_stop_monitoring(self):
        with tempfile.TemporaryDirectory() as directory:
            with (
                patch.object(health, 'EVENTS_CSV', directory),
                self.assertLogs('health', level='WARNING'),
            ):
                health.log_event('ONLINE', 'OFF', 10)


class LoggingTests(unittest.TestCase):
    """Проверки того, что секреты не попадают в журнал."""

    def test_httpx_does_not_log_request_urls(self):
        self.assertFalse(logging.getLogger('httpx').isEnabledFor(logging.INFO))


if __name__ == '__main__':
    unittest.main()

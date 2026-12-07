"""Тесты определения состояния хоста для мониторинга."""

import unittest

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


if __name__ == '__main__':
    unittest.main()

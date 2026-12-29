"""Тесты shell-скриптов: системные команды подменяются заглушками из временного каталога."""

import csv
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


@unittest.skipUnless(os.name == 'posix', 'скрипты запускаются только в Linux')
class ScriptTestCase(unittest.TestCase):
    """Общая подготовка: каталог с заглушками и журнал их вызовов."""

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.dir = Path(directory.name)
        self.calls = self.dir / 'calls'
        self.calls.touch()
        self.env = {
            **os.environ,
            'PATH': f'{self.dir}:{os.environ["PATH"]}',
            'GW': '192.0.2.1',
            'CON': 'Test network',
        }

    def stub(self, name, body='exit 0'):
        """Команда-заглушка, которая записывает свои аргументы."""
        path = self.dir / name
        path.write_text(f'#!/bin/bash\necho "{name} $*" >> "{self.calls}"\n{body}\n', encoding='utf-8')
        path.chmod(0o755)

    def run_script(self, name):
        subprocess.run(
            ['bash', str(ROOT / 'scripts' / name)],
            env=self.env,
            check=True,
            capture_output=True,
        )


class WifiGuardTests(ScriptTestCase):
    """Проверки порядка действий при потере связи."""

    def setUp(self):
        super().setUp()
        self.fails = self.dir / 'fails'
        self.reboots = self.dir / 'reboots'
        self.env.update(FAILS=str(self.fails), REBOOTS=str(self.reboots))
        for name in ('nmcli', 'systemctl', 'logger'):
            self.stub(name)
        self.stub('ping', 'exit 1')

    def actions(self):
        """Вызовы nmcli и systemctl в порядке выполнения."""
        lines = self.calls.read_text(encoding='utf-8').splitlines()
        return [line for line in lines if line.startswith(('nmcli', 'systemctl'))]

    def test_actions_escalate_to_reboot(self):
        expected = {
            2: 'nmcli connection up Test network',
            4: 'nmcli connection up Test network',
            6: 'systemctl restart NetworkManager',
            10: 'systemctl reboot',
        }
        for number in range(1, 11):
            before = len(self.actions())
            self.run_script('wifi-guard.sh')
            with self.subTest(fail=number):
                self.assertEqual(self.actions()[before:], [expected[number]] if number in expected else [])
        self.assertEqual(self.reboots.read_text(encoding='utf-8').strip(), '1')

    def test_no_reboot_after_limit(self):
        self.fails.write_text('9\n', encoding='utf-8')
        self.reboots.write_text('3\n', encoding='utf-8')

        self.run_script('wifi-guard.sh')

        self.assertEqual(self.actions(), ['systemctl restart NetworkManager'])
        self.assertEqual(self.fails.read_text(encoding='utf-8').strip(), '6')

    def test_success_clears_counters(self):
        self.stub('ping', 'exit 0')
        self.fails.write_text('5\n', encoding='utf-8')
        self.reboots.write_text('2\n', encoding='utf-8')

        self.run_script('wifi-guard.sh')

        self.assertFalse(self.fails.exists())
        self.assertFalse(self.reboots.exists())
        self.assertEqual(self.actions(), [])

    def test_damaged_counter_is_treated_as_zero(self):
        self.fails.write_text('мусор', encoding='utf-8')

        self.run_script('wifi-guard.sh')

        self.assertEqual(self.fails.read_text(encoding='utf-8').strip(), '1')


class KvmStatsTests(ScriptTestCase):
    """Проверка формата строки со статистикой."""

    def test_rows_match_header(self):
        output = self.dir / 'stats.csv'
        self.env['STATS_CSV'] = str(output)
        self.stub('journalctl', (
            'if [ "$2" = kvmd ]; then '
            'printf "Invalid response checksum\\nToo short response\\nToo short response\\n"; fi'
        ))
        self.stub('vmstat', 'echo "0 0 0 0 0 0 0 0 0 0 0 0 9 8 83 0 0"')
        self.stub('vcgencmd', 'echo throttled=0x0')
        self.stub('systemctl')
        self.stub('ping', 'echo "rtt min/avg/max/mdev = 1.0/2.5/4.0/0.5 ms"')

        self.run_script('kvm-stats.sh')
        self.run_script('kvm-stats.sh')

        with output.open(newline='', encoding='utf-8') as file:
            rows = list(csv.DictReader(file))
        self.assertEqual(len(rows), 2)
        for row in rows:
            self.assertNotIn(None, row)
            self.assertNotIn(None, row.values())
            self.assertEqual(
                {key: row[key] for key in (
                    'cpu_idle_pct', 'throttled', 'hid_checksum', 'hid_short', 'wifi_guard', 'kvmd', 'gw_ms',
                )},
                {
                    'cpu_idle_pct': '83', 'throttled': '0x0', 'hid_checksum': '1',
                    'hid_short': '2', 'wifi_guard': '0', 'kvmd': '1', 'gw_ms': '2.5',
                },
            )


if __name__ == '__main__':
    unittest.main()

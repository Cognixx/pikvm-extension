#!/usr/bin/env python3
"""Проверка плагина CH9329 без оборудования.

Скрипт поднимает на псевдотерминале эмулятор микросхемы CH9329, запускает на нём
настоящий плагин kvmd и вносит в обмен одинаковые сбои. Так можно сравнить исходную
версию плагина и версию с исправлением:

    python tools/ch9329_bench.py --kvmd /tmp/kvmd-3.291
    python tools/ch9329_bench.py --kvmd /tmp/kvmd-3.291-patched

Работает только в Linux. Нужны пакеты aiofiles, pyserial и setproctitle.
"""

import argparse
import asyncio
import collections
import json
import logging
import os
import random
import select
import sys
import tempfile
import threading
import time
import tty

HEAD = b'\x57\xab'
BYTE_TIME = 10 / 9600  # 8N1, 9600 бод
KEY = 'KeyA'
KEY_CODE = 0x04
STUCK_AFTER = 0.5  # после такой задержки ОС обычно начинает автоповтор


def frame(cmd, data):
    """Кадр ответа CH9329 с контрольной суммой."""
    body = HEAD + bytes([0x00, cmd, len(data)]) + bytes(data)
    return body + bytes([sum(body) % 256])


class Emulator(threading.Thread):
    """Ведомая сторона протокола CH9329: отвечает на команды и помнит нажатые клавиши."""

    def __init__(self, loss=0.0, seed=1):
        super().__init__(daemon=True)
        self.master, self.slave = os.openpty()
        tty.setraw(self.slave)
        self.path = os.ttyname(self.slave)
        self.loss = loss
        self.random = random.Random(seed)
        self.running = True
        self.hung = False
        self.drop_next_release = False
        self.resets = []
        self.faults = collections.Counter()
        self.pressed_at = None
        self.holds = []
        self.presses = 0

    def run(self):
        buf = b''
        while self.running:
            if not select.select([self.master], [], [], 0.05)[0]:
                continue
            buf += os.read(self.master, 256)
            while True:
                start = buf.find(HEAD)
                if start < 0 or len(buf) < start + 6 or len(buf) < start + 6 + buf[start + 4]:
                    break
                size = 6 + buf[start + 4]
                self.handle(buf[start:start + size])
                buf = buf[start + size:]

    def handle(self, request):
        cmd, data = request[3], request[5:-1]
        if cmd == 0x0F:
            self.resets.append(time.monotonic())
            self.hung = False
            self.set_key(False)  # после сброса ОС видит переподключение USB
            self.reply(frame(0x8F, [0]))
            return
        if self.hung:
            return
        is_release = cmd == 0x02 and KEY_CODE not in data
        if is_release and self.drop_next_release:
            self.drop_next_release = False
            self.faults['команда потеряна'] += 1
            return

        fault = None
        if self.random.random() < self.loss:
            fault = self.random.choice(['команда потеряна', 'ответ обрезан', 'байт искажён'])
            self.faults[fault] += 1
        if fault == 'команда потеряна':
            return
        if cmd == 0x02:
            self.set_key(KEY_CODE in data)

        answer = frame(0x81, [0x31, 1, 0, 0, 0, 0, 0, 0]) if cmd == 0x01 else frame(cmd | 0x80, [0])
        if fault == 'байт искажён':
            answer = answer[:-2] + bytes([answer[-2] ^ 0x10]) + answer[-1:]
        if fault == 'ответ обрезан':
            self.reply(answer[:3])
            time.sleep(0.35)  # остаток приходит, когда плагин уже перестал ждать
            self.reply(answer[3:])
            return
        self.reply(answer)

    def reply(self, data):
        time.sleep(len(data) * BYTE_TIME)
        os.write(self.master, data)

    def set_key(self, pressed):
        now = time.monotonic()
        if pressed and self.pressed_at is None:
            self.pressed_at = now
            self.presses += 1
        elif not pressed and self.pressed_at is not None:
            self.holds.append(now - self.pressed_at)
            self.pressed_at = None


class Bench:
    """Плагин kvmd, подключённый к эмулятору, и наблюдение за флагом online."""

    def __init__(self, plugin_class, log_path, **emulator_args):
        self.emulator = Emulator(**emulator_args)
        self.emulator.start()
        self.log_path = log_path
        self.log_from = os.path.getsize(log_path)
        self.plugin = plugin_class(
            device_path=self.emulator.path,
            speed=9600,
            read_timeout=0.3,
            jiggler={'jiggler_enabled': False, 'jiggler_active': False},
        )
        self.offline = 0.0
        self.offline_runs = []

    async def __aenter__(self):
        self.plugin.sysprep()
        while not (await self.plugin.get_state())['online']:
            await asyncio.sleep(0.02)
        self.watcher = asyncio.create_task(self.watch())
        return self

    async def __aexit__(self, *_):
        self.watcher.cancel()
        await self.plugin.cleanup()
        self.emulator.running = False

    async def watch(self):
        since, last = None, time.monotonic()
        while True:
            await asyncio.sleep(0.01)
            now = time.monotonic()
            if (await self.plugin.get_state())['online']:
                if since is not None:
                    self.offline_runs.append(now - since)
                    since = None
            else:
                since = last if since is None else since
                self.offline += now - last
            last = now

    async def press(self, hold=0.08):
        self.plugin.send_key_events([(KEY, True)])
        await asyncio.sleep(hold)
        self.plugin.send_key_events([(KEY, False)])

    def log_lines(self):
        with open(self.log_path, encoding='utf-8') as file:
            file.seek(self.log_from)
            return file.read().splitlines()

    def errors(self):
        text = '\n'.join(self.log_lines())
        return text.count('Too short response') + text.count('Invalid response checksum')


async def lost_release(plugin_class, log_path, wait):
    """Одна потерянная команда отпускания клавиши."""
    async with Bench(plugin_class, log_path) as bench:
        bench.emulator.drop_next_release = True
        await bench.press()
        await asyncio.sleep(wait)
        holds = bench.emulator.holds
        return {
            'клавиша отпущена': bool(holds),
            'клавиша нажата, с': round(holds[0], 2) if holds else f'более {wait:g}',
        }


async def random_noise(plugin_class, log_path, seconds, loss, seed):
    """Случайные сбои во время набора: четыре нажатия в секунду."""
    async with Bench(plugin_class, log_path, loss=loss, seed=seed) as bench:
        sent, finish = 0, time.monotonic() + seconds
        while time.monotonic() < finish:
            await bench.press()
            sent += 1
            await asyncio.sleep(0.17)
        await asyncio.sleep(5)
        emulator = bench.emulator
        holds = emulator.holds + ([] if emulator.pressed_at is None else [time.monotonic() - emulator.pressed_at])
        return {
            'внесено сбоев': sum(emulator.faults.values()),
            'нажатий отправлено': sent,
            'нажатий дошло': emulator.presses,
            'залипаний (дольше 0,5 с)': sum(hold > STUCK_AFTER for hold in holds),
            'самое долгое удержание, с': round(max(holds), 2),
            'HID недоступен, с': round(bench.offline, 1),
            'самый долгий перерыв, с': round(max(bench.offline_runs, default=0), 2),
            'команд сброса': len(emulator.resets),
            'строк об ошибках в журнале': bench.errors(),
        }


async def hang(plugin_class, log_path, seconds):
    """Микросхема перестала отвечать и оживает только после команды сброса."""
    async with Bench(plugin_class, log_path) as bench:
        bench.emulator.hung = True
        started = time.monotonic()
        while bench.emulator.hung and time.monotonic() - started < seconds:
            await asyncio.sleep(0.01)
        await asyncio.sleep(1)
        resets = bench.emulator.resets
        return {
            'связь восстановлена': not bench.emulator.hung,
            'сброс отправлен через, с': round(resets[0] - started, 2) if resets else None,
            'строк об ошибках в журнале': bench.errors(),
        }


def main():
    parser = argparse.ArgumentParser(description=__doc__.split('\n', maxsplit=1)[0])
    parser.add_argument('--kvmd', required=True, help='каталог, в котором лежит пакет kvmd')
    parser.add_argument('--seconds', type=float, default=120, help='длительность набора со сбоями')
    parser.add_argument('--loss', type=float, default=0.02, help='доля обменов со сбоем')
    parser.add_argument('--seed', type=int, default=1)
    args = parser.parse_args()

    sys.path.insert(0, os.path.abspath(args.kvmd))
    log_path = tempfile.NamedTemporaryFile(suffix='.log', delete=False).name
    logging.basicConfig(filename=log_path, level=logging.INFO)
    from kvmd.plugins.hid.ch9329 import Plugin  # pylint: disable=import-outside-toplevel

    async def run():
        return {
            'потеря команды отпускания': await lost_release(Plugin, log_path, wait=10),
            'случайные сбои': await random_noise(Plugin, log_path, args.seconds, args.loss, args.seed),
            'зависание микросхемы': await hang(Plugin, log_path, seconds=30),
        }

    print(json.dumps(asyncio.run(run()), ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()

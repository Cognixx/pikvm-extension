#!/usr/bin/python
"""Отображение состояния PiKVM и Proxmox на OLED-дисплее."""

import logging
import math
import os
import re
import subprocess
import time

from dotenv import load_dotenv
from gpiozero import Button
from luma.core.interface.serial import i2c
from luma.core.render import canvas
from luma.oled.device import ssd1306

import hoststate
import proxmox

load_dotenv()

log = logging.getLogger(__name__)
logging.basicConfig(level=logging.INFO)

_cache = {'t': 0.0, 'v': ['HOST: ?']}


def sh(*cmd):
    """Запуск команды с коротким тайм-аутом и возврат её вывода."""
    try:
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=3,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        log.warning('Не удалось выполнить команду %s: %s', cmd[0], exc)
        return ''
    return result.stdout


def service_up(name):
    """Проверка активности службы systemd."""
    return sh('systemctl', 'is-active', name).strip() == 'active'


def ip4(iface):
    """Получение IPv4-адреса интерфейса или '-' при его отсутствии."""
    match = re.search(
        r'inet (\d+\.\d+\.\d+\.\d+)',
        sh('ip', '-4', '-o', 'addr', 'show', iface),
    )
    return match.group(1) if match else '-'


def cpu_temp():
    """Получение температуры процессора в °C; при ошибке чтения — None."""
    try:
        with open('/sys/class/thermal/thermal_zone0/temp') as temperature:
            return int(temperature.read()) / 1000
    except (OSError, ValueError) as exc:
        log.warning('Не удалось прочитать температуру процессора: %s', exc)
        return None


def mem_used():
    """Расчёт процента использования памяти по данным procfs."""
    with open('/proc/meminfo') as meminfo:
        values = {
            key: int(value.split()[0])
            for line in meminfo
            for key, value in [line.split(':', 1)]
        }
    total = values['MemTotal']
    if total <= 0:
        raise ValueError('Значение MemTotal должно быть больше нуля')
    return 100 * (1 - values['MemAvailable'] / total)


def uptime():
    """Форматирование времени работы системы по данным procfs."""
    with open('/proc/uptime') as uptime_file:
        seconds = int(float(uptime_file.read().split()[0]))
    days, seconds = divmod(seconds, 86400)
    hours, seconds = divmod(seconds, 3600)
    minutes = seconds // 60
    return f'{days}d{hours:02d}h' if days else f'{hours}h{minutes:02d}m'


def wifi_dbm(iface='wlan0'):
    """Получение уровня сигнала Wi-Fi в dBm или None, если он недоступен."""
    try:
        with open('/proc/net/wireless') as wireless:
            for line in wireless:
                if line.strip().startswith(iface):
                    return int(float(line.split()[3]))
    except (OSError, ValueError, IndexError) as exc:
        log.warning('Не удалось прочитать уровень сигнала Wi-Fi: %s', exc)
    return None


def lines():
    """Формирование строк страницы состояния PiKVM."""
    temperature = cpu_temp()
    with open('/proc/loadavg') as loadavg:
        load = loadavg.read().split()[0]
    signal = wifi_dbm()
    return [
        'KVMD: ' + ('UP' if service_up('kvmd') else 'DOWN'),
        'wlan: ' + ip4('wlan0'),
        'vpn:  ' + ip4('wt0'),
        (
            f'CPU temp/load: {temperature:.0f}°C / {load}'
            if temperature is not None
            else f'CPU load: {load}'
        ),
        f'RAM:{mem_used():.0f}% Up:{uptime()}'
        + (f' {signal}dBm' if signal is not None else ''),
    ]


def host_lines():
    """Формирование строк страницы состояния Proxmox с учётом кэша."""
    now = time.monotonic()
    # Повторный опрос Proxmox не нужен, пока перерисовывается эта страница OLED.
    if now - _cache['t'] < 10:
        return _cache['v']

    try:
        status = proxmox.node_status()
        if status is None:
            power = hoststate.kvmd_power()
            host_status = (['HOST: OFF'] if power is False
                           else ['HOST: ON, no API!'] if power else ['HOST: ?'])
            _cache.update(t=now, v=host_status)
            return host_status

        vms = proxmox.vm_resources()
        if vms is None:
            host_status = ['HOST: ?']
            _cache.update(t=now, v=host_status)
            return host_status
        memory, swap = status['memory'], status['swap']
        if memory['total'] <= 0:
            raise ValueError('Proxmox вернул неположительный общий объём памяти')
        running = sum(vm.get('status') == 'running' for vm in vms)
        host_status = [
            'HOST: ON, OS ok',
            f"CPU {status['cpu'] * 100:.0f}% LA {status['loadavg'][0]}",
            (
                f"RAM {100 * memory['used'] / memory['total']:.0f}% "
                f"SW {100 * swap['used'] / swap['total'] if swap['total'] > 0 else 0:.0f}%"
            ),
            f"Up {status['uptime'] // 86400}d{status['uptime'] % 86400 // 3600:02d}h",
            f'VM: {running}/{len(vms)} run',
        ]
    except (
        KeyError,
        TypeError,
        ValueError,
        ZeroDivisionError,
    ) as exc:
        log.warning('Не удалось получить состояние Proxmox: %s', exc)
        host_status = ['HOST: ?']

    _cache.update(t=now, v=host_status)
    return host_status


def main():
    """Инициализация OLED и запуск цикла управления кнопкой."""
    on_seconds = float(os.environ['ON_SECONDS'])
    page_seconds = float(os.environ['PAGE_SECONDS'])
    if (
        not math.isfinite(on_seconds)
        or not math.isfinite(page_seconds)
        or on_seconds <= 0
        or page_seconds <= 0
    ):
        raise ValueError(
            'Значения ON_SECONDS и PAGE_SECONDS должны быть больше нуля'
        )

    device = ssd1306(i2c(port=1, address=0x3C), width=128, height=64)
    device.contrast(32)
    deadline = 0.0

    def wake():
        nonlocal deadline
        deadline = time.monotonic() + on_seconds

    button = Button(int(os.environ['BUTTON_PIN']), bounce_time=0.05)
    button.when_pressed = wake

    is_on = False
    last = None
    last_draw = 0.0
    device.hide()

    while True:
        now = time.monotonic()
        page = int(now // page_seconds) % 2
        if now < deadline:
            if not is_on:
                device.show()
                is_on, last, last_draw = True, None, 0.0
            if now - last_draw >= 1:
                current = lines() if page == 0 else host_lines()
                if current != last:
                    with canvas(device) as draw:
                        for index, text in enumerate(current):
                            draw.text((0, index * 12), text, fill='white')
                    last = current
                last_draw = now
        elif is_on:
            device.hide()
            is_on = False
        time.sleep(0.1)


if __name__ == '__main__':
    main()

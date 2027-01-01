#!/usr/bin/python
"""Мониторинг питания PiKVM и доступности Proxmox с уведомлениями в Telegram."""

import asyncio
import csv
import logging
import math
import os
import time
from collections import deque

from dotenv import load_dotenv
from telegram import Bot
from telegram.error import BadRequest, Forbidden
from telegram.request import HTTPXRequest

import hoststate
import proxmox

load_dotenv()

LABEL = {
    'OFF': 'выключен',
    'STARTING': 'загружается',
    'ONLINE': 'работает',
    'DOWN': 'не отвечает',
}
MAX_PENDING_MESSAGES = 100
EVENTS_CSV = os.getenv('EVENTS_CSV') or '/var/log/kvm-events.csv'

log = logging.getLogger('health')
logging.basicConfig(level=logging.INFO)
# На уровне INFO httpx пишет в журнал полный адрес запроса, а в нём токен бота.
logging.getLogger('httpx').setLevel(logging.WARNING)

pending = deque(maxlen=MAX_PENDING_MESSAGES)


def notify(text):
    """Добавление сообщения с отметкой времени в ограниченную очередь Telegram."""
    if len(pending) == pending.maxlen:
        log.error('Очередь Telegram переполнена; удаляется старое уведомление')
    pending.append(f'[{time.strftime("%H:%M:%S")}] {text}')


async def flush(bot, chat_id):
    """Последовательная отправка сообщений.

    Временно неотправленные сообщения остаются в очереди.
    """
    while pending:
        try:
            await bot.send_message(chat_id, pending[0])
            pending.popleft()
        except (Forbidden, BadRequest) as exc:
            log.error('Неустранимая ошибка Telegram: %s', exc)
            pending.popleft()
        except Exception as exc:
            log.warning('Ошибка Telegram: %s', exc)
            return


def fmt(sec):
    """Форматирование длительности в секундах для текста уведомления."""
    return f'{int(sec // 60)} мин' if sec >= 60 else f'{int(sec)} с'


def log_event(old, new, seconds):
    """Запись перехода между состояниями в CSV-файл для статистики."""
    try:
        with open(EVENTS_CSV, 'a', newline='', encoding='utf-8') as file:
            writer = csv.writer(file)
            if file.tell() == 0:
                writer.writerow(['ts', 'from', 'to', 'seconds_in_previous_state'])
            timestamp = time.strftime('%Y-%m-%dT%H:%M:%S%z')
            writer.writerow([timestamp, old or '', new, round(seconds)])
    except OSError as exc:
        log.warning('Не удалось записать событие в %s: %s', EVENTS_CSV, exc)


def _positive_float(name):
    """Получение положительного конечного числа из переменной окружения."""
    value = float(os.environ[name])
    if not math.isfinite(value) or value <= 0:
        raise ValueError(f'Значение {name} должно быть конечным числом больше нуля')
    return value


def _derive_state(power, pve_online, state, fail_since, now, boot_grace, down_after):
    """Определение состояния хоста.

    Статус Proxmox приоритетнее физического индикатора питания.
    """
    if pve_online:
        return 'ONLINE', None
    if power is False:
        return 'OFF', None
    if power is None:
        return state, fail_since

    if fail_since is None:
        fail_since = now
    limit = boot_grace if state in ('OFF', 'STARTING') else down_after
    if now - fail_since >= limit:
        return 'DOWN', fail_since
    return (
        state if state in ('ONLINE', 'DOWN') else 'STARTING',
        fail_since,
    )


async def main():
    """Опрос PiKVM и Proxmox с уведомлениями об изменении состояния."""
    token = os.environ['TG_TOKEN']
    chat_id = int(os.environ['TG_CHAT_ID'])
    poll_interval = _positive_float('POLL')
    boot_grace = _positive_float('BOOT_GRACE')
    down_after = _positive_float('DOWN_AFTER')
    kvmd_fail_alert = int(os.environ['KVMD_FAIL_ALERT'])
    if kvmd_fail_alert <= 0:
        raise ValueError('Значение KVMD_FAIL_ALERT должно быть больше нуля')

    request = HTTPXRequest(proxy=os.getenv('TG_PROXY') or None)
    bot = Bot(token, request=request)
    state, since, fail_since, kvmd_fail = None, time.monotonic(), None, 0

    # Bot.initialize() сразу обращается к Telegram и без связи завершил бы службу.
    # Поэтому открывается только HTTP-клиент, а сообщения ждут связи в очереди.
    async with request:
        while True:
            now = time.monotonic()
            power = await asyncio.to_thread(hoststate.kvmd_power)
            pve_online = await asyncio.to_thread(proxmox.node_status) is not None

            if power is None:
                kvmd_fail += 1
                if kvmd_fail == kvmd_fail_alert:
                    notify('⚠️ PiKVM: API kvmd недоступен, состояние хоста неизвестно')
            else:
                if kvmd_fail >= kvmd_fail_alert:
                    notify('✅ API kvmd снова отвечает')
                kvmd_fail = 0

            new, fail_since = _derive_state(
                power,
                pve_online,
                state,
                fail_since,
                now,
                boot_grace,
                down_after,
            )
            if new is not None and new != state:
                duration = fmt(now - since)
                if state is None:
                    notify(f'🟢 Мониторинг запущен. Хост: {LABEL[new]}')
                else:
                    message = {
                        ('OFF', 'STARTING'): '⚡ Питание включено, хост загружается',
                        ('STARTING', 'ONLINE'): '✅ Хост загрузился',
                        ('OFF', 'ONLINE'): '✅ Хост включён и доступен',
                        ('DOWN', 'ONLINE'): f'✅ Хост снова доступен (простой {duration})',
                        ('ONLINE', 'DOWN'): (
                            '🔴 Хост не отвечает: питание включено, '
                            'API Proxmox недоступен. Нужен доступ через KVM'
                        ),
                        ('STARTING', 'DOWN'): '🔴 Хост не загрузился за отведённое время',
                        ('ONLINE', 'OFF'): '⚫ Хост выключен',
                        ('DOWN', 'OFF'): f'⚫ Хост выключен (после {duration} недоступности)',
                        ('STARTING', 'OFF'): '⚫ Хост выключен во время загрузки',
                    }.get((state, new))
                    if message:
                        notify(message)
                log_event(state, new, now - since)
                state, since = new, now

            await flush(bot, chat_id)
            await asyncio.sleep(poll_interval)


if __name__ == '__main__':
    asyncio.run(main())

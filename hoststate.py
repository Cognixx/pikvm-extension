"""Получение состояния ATX PiKVM через аутентифицированный HTTPS API."""

import logging
import os
import warnings

import requests
import pyotp

from http_client import get_json

log = logging.getLogger(__name__)


def _totp_code(secret: str) -> str:
    """Генерация кода TOTP с проверкой надёжности секрета."""
    with warnings.catch_warnings():
        warnings.simplefilter('error', pyotp.InsecureSecretWarning)
        return pyotp.TOTP(secret).now()


def kvmd_power() -> bool | None:
    """Получение состояния индикатора питания ATX; при ошибке API — None."""
    username = os.getenv('KVMD_USER')
    password = os.getenv('KVMD_PASS')
    secret = os.getenv('KVMD_SECRET')
    if not username or not password or not secret:
        log.error('Не заданы учётные данные PiKVM или секрет TOTP')
        return None

    try:
        otp = _totp_code(secret)
    except pyotp.InsecureSecretWarning as exc:
        log.error(
            'Секрет KVMD_SECRET должен содержать не менее 128 бит энтропии: %s',
            exc,
        )
        return None
    except (TypeError, ValueError) as exc:
        log.error('Секрет KVMD_SECRET имеет неверный формат: %s', exc)
        return None

    try:
        url = 'https://localhost/api/atx'
        headers = {
            'X-KVMD-User': username,
            'X-KVMD-Passwd': password + otp,
        }
        verify = os.getenv('KVMD_CA_CERT') or True
        try:
            resp = get_json(url, headers, verify=verify)
        except requests.HTTPError as exc:
            if exc.response is None or exc.response.status_code != 403:
                raise

            log.warning('PiKVM отклонил код TOTP; повторяем запрос с новым кодом')
            try:
                otp = _totp_code(secret)
            except pyotp.InsecureSecretWarning as otp_exc:
                log.error(
                    'Секрет KVMD_SECRET должен содержать не менее 128 бит энтропии: %s',
                    otp_exc,
                )
                return None
            except (TypeError, ValueError) as otp_exc:
                log.error('Секрет KVMD_SECRET имеет неверный формат: %s', otp_exc)
                return None

            headers = {
                'X-KVMD-User': username,
                'X-KVMD-Passwd': password + otp,
            }
            resp = get_json(url, headers, verify=verify)

        power = resp['result']['leds']['power']
        if isinstance(power, bool):
            return power
        raise ValueError('PiKVM вернул некорректное состояние индикатора питания')
    except (
        OSError,
        requests.RequestException,
        KeyError,
        TypeError,
        ValueError,
    ) as exc:
        log.warning('Ошибка запроса к API PiKVM: %s', exc)
        return None

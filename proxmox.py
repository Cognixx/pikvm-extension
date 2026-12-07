"""Получение состояния узла и списка виртуальных машин из настроенного API Proxmox."""

import logging
import os
from typing import Any
from urllib.parse import quote

import requests

from http_client import get_json

log = logging.getLogger(__name__)


def _get_data(path: str) -> Any:
    """Получение поля data по пути API Proxmox."""
    try:
        api_url = os.environ['API_URL'].rstrip('/')
        token = os.environ['API_TOKEN']
        verify: bool | str = os.getenv('CA_CERT') or True
        return get_json(
            f'{api_url}{path}',
            {'Authorization': token},
            verify=verify,
        )['data']
    except (requests.RequestException, KeyError, TypeError, ValueError) as exc:
        log.warning('Ошибка запроса к API Proxmox: %s', exc)
        return None


def node_status() -> dict[str, Any] | None:
    """Получение состояния узла; при ошибке API или неверном ответе — None."""
    try:
        node = quote(os.environ['NODE'], safe='')
    except KeyError as exc:
        log.warning('Не задан параметр конфигурации Proxmox: %s', exc)
        return None

    data = _get_data(f'/nodes/{node}/status')
    if data is not None and not isinstance(data, dict):
        log.warning('Ответ API Proxmox со статусом узла имеет неверный формат')
        return None
    return data


def vm_resources() -> list[dict[str, Any]] | None:
    """Получение списка ВМ; при ошибке API или неверном ответе — None."""
    data = _get_data('/cluster/resources?type=vm')
    if data is not None and (
        not isinstance(data, list)
        or not all(isinstance(item, dict) for item in data)
    ):
        log.warning('Ответ API Proxmox со списком ВМ имеет неверный формат')
        return None
    return data

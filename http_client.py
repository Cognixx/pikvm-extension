"""Общие HTTP-функции для аутентифицированных запросов к JSON API."""

from collections.abc import Mapping
from typing import Any

import requests


def get_json(
    url: str,
    headers: Mapping[str, str],
    timeout: float = 3,
    verify: bool | str = True,
) -> Any:
    """Получение и декодирование JSON без перехода по перенаправлениям."""
    response = requests.get(
        url,
        headers=headers,
        timeout=timeout,
        verify=verify,
        allow_redirects=False,
    )
    response.raise_for_status()
    return response.json()

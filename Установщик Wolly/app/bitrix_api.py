"""Запросы к Битрикс24 из Помощника Wolly: профиль и список каналов."""

from __future__ import annotations

import json
import sys
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo


class BitrixError(RuntimeError):
    def __init__(self, code: str, description: str) -> None:
        self.code = code
        self.description = description
        super().__init__(f"{code}: {description}" if description else code)


def configure_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")


def load_json(path: Path, default: dict) -> dict:
    if not path.exists():
        return default
    with path.open(encoding="utf-8") as handle:
        data = json.load(handle)
    if not isinstance(data, dict):
        raise SystemExit(f"{path} должен содержать JSON-объект.")
    return data


def save_json(path: Path, data: dict) -> None:
    temporary = path.with_suffix(path.suffix + ".tmp")
    with temporary.open("w", encoding="utf-8") as handle:
        json.dump(data, handle, ensure_ascii=False, indent=2)
        handle.write("\n")
    temporary.replace(path)


def webhook_url(config: dict) -> str:
    url = str(config.get("webhook_url") or "").strip()
    if not url or "put_your" in url or url.endswith("/rest/"):
        raise SystemExit(
            "В config.json не заполнен webhook_url. "
            "Нужен входящий вебхук сотрудника, от чьего имени уйдёт сообщение."
        )
    return url.rstrip("/") + "/"


def call_bitrix(url: str, method: str, params: dict | None = None) -> dict:
    body = json.dumps(params or {}, ensure_ascii=False).encode("utf-8")
    request = urllib.request.Request(
        url + method,
        data=body,
        headers={"Content-Type": "application/json; charset=utf-8", "Accept": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            raw = response.read().decode("utf-8")
    except urllib.error.HTTPError as error:
        raw = error.read().decode("utf-8", errors="replace")
    except urllib.error.URLError as error:
        raise SystemExit(f"Нет связи с Битрикс24: {error.reason}") from error
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError as error:
        raise SystemExit(f"Битрикс24 вернул не JSON ({method}): {raw[:500]}") from error
    if isinstance(payload, dict) and payload.get("error"):
        raise BitrixError(str(payload.get("error")), str(payload.get("error_description") or ""))
    if not isinstance(payload, dict):
        raise SystemExit(f"Неожиданный ответ {method}: {raw[:500]}")
    return payload


def timezone_of(config: dict) -> ZoneInfo | timezone:
    name = str(config.get("timezone") or "Europe/Moscow")
    try:
        return ZoneInfo(name)
    except Exception:
        if name == "Europe/Moscow":
            return timezone(timedelta(hours=3))
        raise SystemExit(f"Неизвестная timezone в config.json: {name}")


def parse_send_at(value: str, zone: ZoneInfo | timezone) -> datetime:
    text = value.strip()
    if text.endswith("Z"):
        moment = datetime.fromisoformat(text.replace("Z", "+00:00"))
    else:
        moment = datetime.fromisoformat(text)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=zone)
    return moment.astimezone(zone)

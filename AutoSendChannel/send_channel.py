#!/usr/bin/env python3
"""Отложенная отправка сообщений в канал Битрикс24.

В интерфейсе Битрикс24 отложенная отправка есть у чатов и ленты, у каналов её нет.
Сообщение уходит методом im.message.add в момент запуска. Очередь и время
хранятся в config.json, факт отправки — в sent.json, чтобы повторный запуск
не продублировал пост.

Вебхук всегда пишет от сотрудника, который его создал. Чтобы сообщение вышло
от нужного человека, входящий вебхук создаётся в его профиле с правом
«Чат и уведомления» (im).

Команды:
  python send_channel.py whoami
  python send_channel.py channels
  python send_channel.py status
  python send_channel.py send --id announce-1
  python send_channel.py run
  python send_channel.py run --dry-run

Сервис server.py сам проверяет очередь каждые 30 секунд и отправляет
только те записи, у которых send_at уже наступил. Команда run делает то же
один раз и подходит для проверки.
"""

from __future__ import annotations

import argparse
import base64
import json
import sys
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent
DEFAULT_CONFIG = ROOT / "config.json"
DEFAULT_STATE = ROOT / "sent.json"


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
        headers={
            "Content-Type": "application/json; charset=utf-8",
            "Accept": "application/json",
        },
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
        raise BitrixError(
            str(payload.get("error")),
            str(payload.get("error_description") or ""),
        )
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


def parse_send_at(value: str, zone: ZoneInfo) -> datetime:
    text = value.strip()
    if text.endswith("Z"):
        moment = datetime.fromisoformat(text.replace("Z", "+00:00"))
    else:
        moment = datetime.fromisoformat(text)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=zone)
    return moment.astimezone(zone)


def channel_dialog_id(value: str) -> str:
    text = str(value or "").strip()
    if not text:
        raise SystemExit("У сообщения не заполнен channel_id.")
    lowered = text.lower()
    if lowered.startswith("chat") or lowered.startswith("sg"):
        return lowered
    if text.isdigit():
        return f"chat{text}"
    raise SystemExit(
        f"channel_id «{text}» не похож на идентификатор канала. "
        "Нужен chat12345 или числовой id из команды channels."
    )


def messages_of(config: dict) -> list[dict]:
    items = config.get("messages")
    if not isinstance(items, list) or not items:
        raise SystemExit("В config.json нет массива messages.")
    prepared: list[dict] = []
    seen: set[str] = set()
    for index, item in enumerate(items, start=1):
        if not isinstance(item, dict):
            raise SystemExit(f"messages[{index}] должен быть объектом.")
        message_id = str(item.get("id") or "").strip()
        if not message_id:
            raise SystemExit(f"messages[{index}] без id. Id нужен, чтобы не отправить пост дважды.")
        if message_id in seen:
            raise SystemExit(f"Повторяется id сообщения: {message_id}")
        seen.add(message_id)
        text = item.get("text") if isinstance(item.get("text"), str) else ""
        images = item.get("images") if isinstance(item.get("images"), list) else []
        legacy = str(item.get("image") or "").strip()
        if not text.strip() and not images and not legacy:
            raise SystemExit(f"У сообщения {message_id} нет текста и картинки.")
        item["text"] = text
        prepared.append(item)
    return prepared


def find_message(config: dict, message_id: str) -> dict:
    for item in messages_of(config):
        if item["id"] == message_id:
            return item
    known = ", ".join(item["id"] for item in messages_of(config))
    raise SystemExit(f"Сообщение {message_id} не найдено. В конфиге есть: {known}")


def cmd_whoami(config: dict) -> int:
    payload = call_bitrix(webhook_url(config), "profile")
    user = payload.get("result") or {}
    name = " ".join(
        part
        for part in (user.get("NAME"), user.get("LAST_NAME"))
        if part
    ).strip() or user.get("NAME") or "без имени"
    print(f"Вебхук принадлежит: {name} (ID {user.get('ID')})")
    print("Сообщения в канал уйдут от этого сотрудника.")
    return 0


def cmd_channels(config: dict) -> int:
    url = webhook_url(config)
    offset = 0
    found = 0
    while True:
        payload = call_bitrix(
            url,
            "im.recent.list",
            {
                "ONLY_CHANNEL": "Y",
                "SKIP_OPENLINES": "Y",
                "UNREAD_ONLY": "N",
                "OFFSET": offset,
                "LIMIT": 50,
            },
        )
        result = payload.get("result") or {}
        items = result.get("items") or []
        for item in items:
            chat = item.get("chat") or {}
            dialog_id = item.get("id") or ""
            title = item.get("title") or chat.get("name") or "без названия"
            chat_type = chat.get("type") or item.get("type") or ""
            can_post = (chat.get("permissions") or {}).get("can_post", "")
            print(f"{dialog_id}\t{title}\ttype={chat_type}\tcan_post={can_post}")
            found += 1
        if not result.get("hasMore") or not items:
            break
        offset += len(items)
    if found == 0:
        print(
            "Каналы не найдены. Вебхук видит только каналы своего владельца. "
            "Проверьте, что сотрудник подписан на канал и у вебхука есть право im."
        )
    return 0


def image_files(item: dict) -> list[Path]:
    raw_paths: list[str] = []
    images = item.get("images")
    if isinstance(images, list):
        raw_paths.extend(str(path).strip() for path in images if str(path).strip())
    legacy = str(item.get("image") or "").strip()
    if legacy and legacy not in raw_paths:
        raw_paths.append(legacy)
    resolved: list[Path] = []
    for raw in raw_paths:
        path = Path(raw)
        if not path.is_absolute():
            path = ROOT / path
        if not path.is_file():
            raise SystemExit(f"Файл картинки не найден: {path}")
        resolved.append(path)
    return resolved


def send_with_image(url: str, dialog_id: str, text: str, path: Path) -> object:
    content = base64.b64encode(path.read_bytes()).decode("ascii")
    payload = call_bitrix(
        url,
        "im.v2.File.upload",
        {
            "dialogId": dialog_id,
            "fields": {
                "name": path.name,
                "content": content,
                "message": text,
            },
        },
    )
    result = payload.get("result") or {}
    if isinstance(result, dict):
        return result.get("messageId") or result.get("MESSAGE_ID") or result
    return result


def send_message(config: dict, item: dict, state: dict, state_path: Path, dry_run: bool) -> None:
    message_id = str(item["id"])
    dialog_id = channel_dialog_id(str(item.get("channel_id")))
    text = str(item.get("text") or "")
    pictures = image_files(item)
    if message_id in state:
        previous = state[message_id].get("bitrix_message_id")
        print(f"Пропуск {message_id}: уже отправлено, id сообщения в Битрикс24 = {previous}")
        return
    if dry_run:
        names = ", ".join(path.name for path in pictures)
        extra = f" + {names}" if names else ""
        print(f"DRY-RUN {message_id} -> {dialog_id}: {text[:120]}{extra}")
        return

    url = webhook_url(config)
    bitrix_id = None
    if text.strip():
        payload = call_bitrix(
            url,
            "im.message.add",
            {
                "DIALOG_ID": dialog_id,
                "MESSAGE": text,
                "SYSTEM": "N",
                "URL_PREVIEW": "Y" if item.get("url_preview", True) else "N",
            },
        )
        bitrix_id = payload.get("result")
    if pictures:
        for picture in pictures:
            bitrix_id = send_with_image(url, dialog_id, "", picture) or bitrix_id
    elif bitrix_id is None:
        payload = call_bitrix(
            url,
            "im.message.add",
            {
                "DIALOG_ID": dialog_id,
                "MESSAGE": text,
                "SYSTEM": "N",
                "URL_PREVIEW": "Y" if item.get("url_preview", True) else "N",
            },
        )
        bitrix_id = payload.get("result")
    zone = timezone_of(config)
    state[message_id] = {
        "bitrix_message_id": bitrix_id,
        "channel_id": dialog_id,
        "sent_at": datetime.now(zone).isoformat(timespec="seconds"),
    }
    save_json(state_path, state)
    print(f"Отправлено {message_id} в {dialog_id}, id сообщения = {bitrix_id}")


def cmd_send(config: dict, message_id: str, state_path: Path, dry_run: bool) -> int:
    state = load_json(state_path, {})
    send_message(config, find_message(config, message_id), state, state_path, dry_run)
    return 0


def cmd_status(config: dict, state_path: Path) -> int:
    zone = timezone_of(config)
    state = load_json(state_path, {})
    now = datetime.now(zone)
    for item in messages_of(config):
        message_id = str(item["id"])
        if message_id in state:
            record = state[message_id]
            print(
                f"отправлено\t{message_id}\t"
                f"{record.get('sent_at')}\tbitrix={record.get('bitrix_message_id')}"
            )
            continue
        raw_when = str(item.get("send_at") or "").strip()
        if not raw_when:
            print(f"без времени\t{message_id}\tкоманда send отправит сразу, run пропустит")
            continue
        when = parse_send_at(raw_when, zone)
        mark = "пора отправлять" if when <= now else "ожидает"
        print(f"{mark}\t{message_id}\t{when.isoformat(timespec='seconds')}\t{item.get('channel_id')}")
    return 0


def cmd_run(config: dict, state_path: Path, dry_run: bool) -> int:
    zone = timezone_of(config)
    state = load_json(state_path, {})
    now = datetime.now(zone)
    due = 0
    errors = 0
    for item in messages_of(config):
        message_id = str(item["id"])
        raw_when = str(item.get("send_at") or "").strip()
        if not raw_when:
            print(f"Пропуск {message_id}: нет send_at.")
            continue
        when = parse_send_at(raw_when, zone)
        if when > now:
            print(f"Рано для {message_id}: {when.isoformat(timespec='seconds')}")
            continue
        due += 1
        try:
            send_message(config, item, state, state_path, dry_run)
        except BitrixError as error:
            errors += 1
            print(f"Ошибка {message_id}: {error}", file=sys.stderr)
    if due == 0:
        print("Нет сообщений к отправке.")
    return 1 if errors else 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Отложенная отправка в канал Битрикс24")
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    parser.add_argument("--state", type=Path, default=DEFAULT_STATE)
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("whoami", help="Показать сотрудника, от чьего имени пишет вебхук")
    sub.add_parser("channels", help="Список каналов, которые видит владелец вебхука")
    sub.add_parser("status", help="Очередь: что отправлено и что ещё ждёт")

    send = sub.add_parser("send", help="Отправить одно сообщение сразу, не глядя на send_at")
    send.add_argument("--id", required=True, help="id записи в config.json")
    send.add_argument("--dry-run", action="store_true")

    run = sub.add_parser("run", help="Отправить все сообщения, у которых время уже наступило")
    run.add_argument("--dry-run", action="store_true")
    return parser


def main(argv: list[str] | None = None) -> int:
    configure_stdio()
    args = build_parser().parse_args(argv)
    if not args.config.exists():
        raise SystemExit(
            f"Нет файла {args.config}. Скопируйте config.example.json в config.json и заполните его."
        )
    config = load_json(args.config, {})
    try:
        if args.command == "whoami":
            return cmd_whoami(config)
        if args.command == "channels":
            return cmd_channels(config)
        if args.command == "status":
            return cmd_status(config, args.state)
        if args.command == "send":
            return cmd_send(config, args.id, args.state, args.dry_run)
        if args.command == "run":
            log = open(ROOT / "send.log", "a", encoding="utf-8")
            sys.stdout = log
            sys.stderr = log
            print(f"\n--- {datetime.now().isoformat(timespec='seconds')} ---")
            return cmd_run(config, args.state, args.dry_run)
    except BitrixError as error:
        print(f"Битрикс24: {error}", file=sys.stderr)
        if error.code in {"insufficient_scope", "ACCESS_DENIED", "ACCESS_ERROR"}:
            print(
                "Проверьте право вебхука «Чат и уведомления» (im) "
                "и что сотрудник может публиковать в этот канал.",
                file=sys.stderr,
            )
        return 1
    raise SystemExit(f"Неизвестная команда: {args.command}")


if __name__ == "__main__":
    raise SystemExit(main())

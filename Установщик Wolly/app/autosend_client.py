"""Клиент Помощника Wolly к сервису AutoSendChannel."""

from __future__ import annotations

import json
import socket
import threading
import urllib.error
import urllib.parse
import urllib.request


class AutoSendError(RuntimeError):
    pass


class AutoSendClient:
    def __init__(self, base_url: str, token: str) -> None:
        self.base_url = base_url.rstrip("/")
        self.token = token

    def _reachable(self) -> None:
        parsed = urllib.parse.urlparse(self.base_url)
        host = parsed.hostname
        port = parsed.port or (443 if parsed.scheme == "https" else 80)
        if not host:
            raise AutoSendError("Соединение не установлено")
        outcome: dict[str, OSError] = {}

        def connect() -> None:
            try:
                socket.create_connection((host, port), timeout=3).close()
            except OSError as error:
                outcome["error"] = error

        thread = threading.Thread(target=connect, daemon=True)
        thread.start()
        thread.join(4)
        if thread.is_alive() or "error" in outcome:
            raise AutoSendError("Соединение не установлено")

    def ping(self) -> None:
        self._reachable()
        request = urllib.request.Request(self.base_url + "/v1/health", method="GET")
        try:
            with urllib.request.urlopen(request, timeout=4) as response:
                response.read()
        except (urllib.error.URLError, TimeoutError, OSError) as error:
            raise AutoSendError("Сервер не отвечает") from error

    def check(self) -> None:
        self._reachable()
        request = urllib.request.Request(self.base_url + "/v1/health", method="GET")
        try:
            with urllib.request.urlopen(request, timeout=4) as response:
                response.read()
        except (urllib.error.URLError, TimeoutError, OSError) as error:
            raise AutoSendError("Соединение не установлено") from error
        try:
            self._request("GET", "/v1/tasks?owner_id=0", timeout=8)
        except AutoSendError as error:
            if "Нет доступа" in str(error):
                raise AutoSendError("Ключ не подходит к этому серверу.") from error
            raise

    def _request(self, method: str, path: str, payload: dict | None = None, timeout: int = 60) -> dict:
        data = None if payload is None else json.dumps(payload, ensure_ascii=False).encode("utf-8")
        request = urllib.request.Request(
            self.base_url + path,
            data=data,
            headers={
                "Authorization": f"Bearer {self.token}",
                "Accept": "application/json",
                "Content-Type": "application/json; charset=utf-8",
            },
            method=method,
        )
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                raw = response.read().decode("utf-8")
        except urllib.error.HTTPError as error:
            raw = error.read().decode("utf-8", errors="replace")
            try:
                body = json.loads(raw)
                message = str(body.get("error") or raw)
            except json.JSONDecodeError:
                message = raw or error.reason
            raise AutoSendError(message) from error
        except urllib.error.URLError as error:
            raise AutoSendError(f"Нет связи с AutoSendChannel: {error.reason}") from error
        try:
            parsed = json.loads(raw) if raw else {}
        except json.JSONDecodeError as error:
            raise AutoSendError("AutoSendChannel вернул не JSON.") from error
        if not isinstance(parsed, dict):
            raise AutoSendError("Неожиданный ответ AutoSendChannel.")
        return parsed

    def list_tasks(self, owner_id: str) -> list[dict]:
        payload = self._request("GET", f"/v1/tasks?owner_id={owner_id}", timeout=8)
        tasks = payload.get("tasks")
        return tasks if isinstance(tasks, list) else []

    def create_task(self, task: dict) -> dict:
        payload = self._request("POST", "/v1/tasks", task)
        created = payload.get("task")
        if not isinstance(created, dict):
            raise AutoSendError("AutoSendChannel не вернул задачу.")
        return created

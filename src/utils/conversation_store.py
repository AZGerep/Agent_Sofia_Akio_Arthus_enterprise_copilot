"""Durable conversation/feedback store facade.

This is intentionally small and filesystem-backed for App Service mounted storage.
It is safe enough for pilot production only when SOFIA_DATA_DIR points to durable
storage. For scale/HA, replace this interface with Postgres/Cosmos/Fabric Delta
without changing API callers.
"""
from __future__ import annotations

import asyncio
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from src.utils.config import get_settings


class StoreCorruptionError(RuntimeError):
    pass


class JsonFileStore:
    def __init__(self, filename: str) -> None:
        data_dir = Path(get_settings().data_dir)
        data_dir.mkdir(parents=True, exist_ok=True)
        self.path = data_dir / filename
        self._lock = asyncio.Lock()

    async def _read_all(self) -> dict[str, Any]:
        if not self.path.exists():
            return {}
        try:
            payload = self.path.read_text(encoding="utf-8")
            if not payload.strip():
                return {}
            data = json.loads(payload)
            if not isinstance(data, dict):
                raise StoreCorruptionError(f"{self.path.name} does not contain a JSON object")
            return data
        except json.JSONDecodeError as exc:
            quarantine = self.path.with_suffix(self.path.suffix + f".corrupt.{int(datetime.now(timezone.utc).timestamp())}")
            os.replace(self.path, quarantine)
            raise StoreCorruptionError(f"{self.path.name} is corrupted and was quarantined as {quarantine.name}") from exc

    async def _write_all(self, data: dict[str, Any]) -> None:
        tmp = self.path.with_suffix(self.path.suffix + ".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
        try:
            os.chmod(tmp, 0o600)
        except PermissionError:
            pass
        os.replace(tmp, self.path)

    async def get(self, key: str) -> Any | None:
        async with self._lock:
            return (await self._read_all()).get(key)

    async def upsert(self, key: str, value: Any) -> None:
        async with self._lock:
            data = await self._read_all()
            data[key] = value
            await self._write_all(data)

    async def delete(self, key: str) -> bool:
        async with self._lock:
            data = await self._read_all()
            existed = key in data
            data.pop(key, None)
            await self._write_all(data)
            return existed

    async def values(self) -> list[Any]:
        async with self._lock:
            return list((await self._read_all()).values())

    async def filter_values(self, predicate: Callable[[Any], bool]) -> list[Any]:
        async with self._lock:
            data = await self._read_all()
            return [value for value in data.values() if predicate(value)]

    async def delete_where(self, predicate: Callable[[Any], bool]) -> int:
        async with self._lock:
            data = await self._read_all()
            keys = [key for key, value in data.items() if predicate(value)]
            for key in keys:
                data.pop(key, None)
            await self._write_all(data)
            return len(keys)


conversation_store = JsonFileStore("conversations.json")
feedback_store = JsonFileStore("feedback.json")


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


async def register_conversation(thread_id: str, user_id_hash: str, metadata: dict[str, Any] | None = None) -> None:
    await conversation_store.upsert(
        thread_id,
        {
            "thread_id": thread_id,
            "user_id_hash": user_id_hash,
            "metadata": metadata or {},
            "updated_at": utc_now_iso(),
        },
    )


async def conversation_exists(thread_id: str) -> bool:
    return await conversation_store.get(thread_id) is not None


async def get_conversation(thread_id: str) -> dict[str, Any] | None:
    value = await conversation_store.get(thread_id)
    return value if isinstance(value, dict) else None


async def ensure_thread_owner(thread_id: str, subject: str, *, allow_create: bool = True) -> None:
    existing = await get_conversation(thread_id)
    if existing is None:
        if allow_create:
            await register_conversation(thread_id, f"subject:{subject}", {"auth_subject": subject, "created_via": "realtime"})
            return
        raise PermissionError("thread_not_found")
    metadata = existing.get("metadata") if isinstance(existing.get("metadata"), dict) else {}
    owner = metadata.get("auth_subject")
    if owner and owner != subject:
        raise PermissionError("thread_forbidden")


async def export_user_data(user_id_hash: str) -> dict[str, Any]:
    conversations = await conversation_store.filter_values(lambda item: item.get("user_id_hash") == user_id_hash)
    conversation_ids = {item.get("thread_id") for item in conversations}
    feedback = await feedback_store.filter_values(lambda item: item.get("conversation_id") in conversation_ids)
    return {
        "user_id_hash": user_id_hash,
        "conversations": conversations,
        "feedback": feedback,
        "exported_at": utc_now_iso(),
    }


async def delete_user_data(user_id_hash: str) -> dict[str, int]:
    conversations = await conversation_store.filter_values(lambda item: item.get("user_id_hash") == user_id_hash)
    conversation_ids = {item.get("thread_id") for item in conversations}
    deleted_conversations = await conversation_store.delete_where(lambda item: item.get("user_id_hash") == user_id_hash)
    deleted_feedback = await feedback_store.delete_where(lambda item: item.get("conversation_id") in conversation_ids)
    return {"deleted_conversations": deleted_conversations, "deleted_feedback": deleted_feedback}

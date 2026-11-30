"""Composition adapter to existing ProvenanceChatArchive without creating competing stores."""
from __future__ import annotations

from typing import Any
import uuid


class ChroniclerBridge:
    """Sends available turn records to an existing Chronicler archive and surfaces capture failures."""

    def __init__(self, archive: Any = None):
        self.archive = archive
        self._headers_written: set[str] = set()

    @staticmethod
    def conversation_id_for(session_id: str) -> str:
        return "chat_" + uuid.uuid5(uuid.NAMESPACE_URL, f"bounded_mind:{session_id}").hex

    @staticmethod
    def _event_id(session_id: str, turn_id: str, kind: str) -> str:
        return "evt_" + uuid.uuid5(uuid.NAMESPACE_URL, f"{session_id}:{turn_id}:{kind}").hex

    def record_turn(
        self,
        *,
        session_id: str,
        turn_id: str,
        timestamp_utc: str,
        user_record: dict[str, Any],
        assistant_record: dict[str, Any],
    ) -> dict[str, Any]:
        if self.archive is None or not getattr(self.archive, "enabled", False):
            return {
                "archived": False,
                "capture_failure": "archive_unconfigured_or_disabled",
                "events": [],
            }

        conv_id = self.conversation_id_for(session_id)
        try:
            if conv_id not in self._headers_written:
                existing = self.archive.read(conv_id)
                if not existing.get("events"):
                    header_id = self._event_id(session_id, "conversation", "header")
                    self.archive.append(
                        conv_id,
                        header_id,
                        {
                            "type": "conversation",
                            "timestamp": timestamp_utc,
                            "application": "Dungeon OS Bounded-Mind Experiment",
                            "session_id": session_id,
                        },
                    )
                self._headers_written.add(conv_id)
            r_user = self.archive.append(conv_id, self._event_id(session_id, turn_id, "user"), user_record)
            r_asst = self.archive.append(conv_id, self._event_id(session_id, turn_id, "assistant"), assistant_record)
        except (OSError, ValueError, RuntimeError) as exc:
            return {
                "archived": False,
                "capture_failure": f"{type(exc).__name__}: {exc}",
                "events": [],
            }

        return {
            "archived": True,
            "conversation_id": conv_id,
            "events": [r_user, r_asst],
        }

    def audit_replay(self, session_id: str) -> dict[str, Any]:
        if self.archive is None or not getattr(self.archive, "enabled", False):
            return {"available": False, "reason": "archive_unconfigured_or_disabled", "events": []}
        conv_id = self.conversation_id_for(session_id)
        try:
            data = self.archive.read(conv_id)
        except (OSError, ValueError, RuntimeError) as exc:
            return {"available": False, "reason": f"{type(exc).__name__}: {exc}", "events": []}
        return {"available": True, "conversation_id": conv_id, "events": data.get("events", [])}

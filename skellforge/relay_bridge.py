"""Opt-in read-only Skell Relay bridge. No network, files or command execution.

The host must pass an authenticated RelaySession (from SkellLang) and bind
it to an independently authorized peer. This adapter never provisions keys.
"""
from __future__ import annotations
from typing import Protocol
from . import __version__


class Session(Protocol):
    def open(self, frame: bytes) -> dict: ...
    def seal(self, message: dict) -> bytes: ...


def describe():
    """Static, non-sensitive capability description; no filesystem probing."""
    return {"component": "SkellForge", "version": str(__version__),
            "protocol": 1, "operations": ["forge.describe"],
            "build_execution": False, "file_access": False}


class ReadOnlyBridge:
    def __init__(self, session: Session, *, authorized: bool = False):
        # Explicit owner-side opt-in; never infer authorization from a message.
        if authorized is not True:
            raise PermissionError("Relay bridge requires explicit authorization")
        self._session = session

    def handle(self, frame: bytes) -> bytes:
        # Only authenticated and validated messages from RelaySession.open.
        msg = self._session.open(frame)
        if msg["kind"] != "request":
            raise ValueError("Relay bridge requires a request")
        operation = msg["operation"]
        if operation == "forge.describe" and msg["payload"] == {}:
            kind, payload = "result", describe()
        else:
            kind, payload = "error", {"code": "not_allowed"}
        return self._session.seal({
            "v": 1, "kind": kind, "id": msg["id"], "reply_to": msg["id"],
            "operation": operation, "payload": payload})

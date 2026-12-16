import unittest
from skellforge.relay_bridge import ReadOnlyBridge


class SessionStub:
    """Transport contract test double; not cryptography validation."""
    def __init__(self, message):
        self.message = message
        self.output = None
    def open(self, frame):
        if frame != b"authenticated":
            raise ValueError("authentication failed")
        return self.message
    def seal(self, message):
        self.output = message
        return b"sealed"


def request(op="forge.describe", payload=None, kind="request"):
    return {"v": 1, "kind": kind, "id": "r1", "reply_to": None,
            "operation": op, "payload": {} if payload is None else payload}


class RelayBridgeTests(unittest.TestCase):
    def test_owner_opt_in(self):
        with self.assertRaises(PermissionError):
            ReadOnlyBridge(SessionStub(request()))
        with self.assertRaises(PermissionError):
            ReadOnlyBridge(SessionStub(request()), authorized=1)

    def test_describe(self):
        session = SessionStub(request())
        bridge = ReadOnlyBridge(session, authorized=True)
        self.assertEqual(bridge.handle(b"authenticated"), b"sealed")
        self.assertEqual(session.output["reply_to"], "r1")
        self.assertEqual(session.output["kind"], "result")
        self.assertFalse(session.output["payload"]["build_execution"])
        self.assertEqual(session.output["payload"]["operations"], ["forge.describe"])

    def test_deny_mutations_and_arguments(self):
        for msg in (request("forge.build"), request("forge.run"),
                    request("forge.describe", {"path": "../../private"})):
            session = SessionStub(msg)
            ReadOnlyBridge(session, authorized=True).handle(b"authenticated")
            self.assertEqual(session.output["kind"], "error")
            self.assertEqual(session.output["payload"], {"code": "not_allowed"})

    def test_reject_invalid_transport_and_kind(self):
        for kind in ("result", "event"):
            session = SessionStub(request(kind=kind))
            bridge = ReadOnlyBridge(session, authorized=True)
            with self.assertRaises(ValueError):
                bridge.handle(b"authenticated")
            with self.assertRaises(ValueError):
                bridge.handle(b"tampered")
            self.assertIsNone(session.output)

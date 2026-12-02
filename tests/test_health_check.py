"""Exercise heartbeat alerts without contacting AWS."""

from dataclasses import replace
import unittest
from unittest.mock import Mock

from health_check.handler import AlertState, HealthChecker, LEASE_MS, MIN_PUBLISH_TIME_MS, heartbeat_issue

NOW = 1_767_225_600_000  # 2026-01-01T00:00:00Z


def online(received="2026-01-01T00:00:00Z", event_time="2026-01-01T00:00:00Z") -> dict:
    return {"received_at_utc": received, "payload": {"state": "online", "event_time_utc": event_time}}


class MemoryHealth:
    def __init__(self) -> None:
        self.snapshots = {"cnc-01": online()}
        self.states = {}
        self.on_claim = None

    def status(self, machine_id: str) -> dict | None:
        return self.snapshots.get(machine_id)

    def alert_state(self, machine_id: str) -> AlertState:
        return self.states.get(machine_id, AlertState())

    def save(self, machine_id: str, previous_revision: str | None, state: AlertState) -> bool:
        if self.alert_state(machine_id).revision != previous_revision:
            return False
        self.states[machine_id] = state
        if state.lease_until_ms and self.on_claim is not None:
            self.on_claim()
        return True


class HealthTests(unittest.TestCase):
    def setUp(self) -> None:
        self.store = MemoryHealth()
        self.publish = Mock()
        self.now = NOW
        self.checker = HealthChecker(self.store, self.publish, ("cnc-01",), 180, 60, lambda: self.now)

    def test_healthy_is_read_only(self) -> None:
        self.assertEqual(self.checker.evaluate(), {"checked": 1, "healthy": 1, "unhealthy": 0,
                                                   "alerts_published": 0})
        self.assertEqual(self.store.states, {})
        self.publish.assert_not_called()

    def test_each_timestamp_can_make_online_status_stale(self) -> None:
        old = "2025-12-31T23:57:00Z"
        for snapshot in (online(received=old), online(event_time=old)):
            with self.subTest(snapshot=snapshot):
                self.assertIsNone(heartbeat_issue(snapshot, NOW - 1, 180_000))
                self.assertEqual(heartbeat_issue(snapshot, NOW, 180_000), "HEARTBEAT_STALE")

    def test_missing_state_waits_full_threshold(self) -> None:
        self.store.snapshots.clear()
        self.assertEqual(self.checker.evaluate()["alerts_published"], 0)
        self.now += 179_999
        self.assertEqual(self.checker.evaluate()["alerts_published"], 0)
        self.now += 1
        self.assertEqual(self.checker.evaluate()["alerts_published"], 1)
        self.assertEqual(self.publish.call_args.args[2], "HEARTBEAT_MISSING")

    def test_offline_sends_once_until_recovery_and_obeys_cooldown(self) -> None:
        offline = {"payload": {"state": "offline", "event_time_utc": None}}
        self.store.snapshots["cnc-01"] = offline
        self.assertEqual(self.checker.evaluate()["alerts_published"], 1)
        first_id = self.publish.call_args.args[1]
        self.assertEqual(self.publish.call_args.args[2], "HEARTBEAT_OFFLINE")
        self.store.snapshots["cnc-01"] = online()
        self.assertEqual(self.checker.evaluate()["healthy"], 1)
        self.store.snapshots["cnc-01"] = offline
        self.now += 59_999
        self.assertEqual(self.checker.evaluate()["alerts_published"], 0)
        self.now += 1
        self.assertEqual(self.checker.evaluate()["alerts_published"], 1)
        self.assertNotEqual(self.publish.call_args.args[1], first_id)
        self.now += 600_000
        self.assertEqual(self.checker.evaluate()["alerts_published"], 0)
        self.assertEqual(self.publish.call_count, 2)

    def test_rechecks_status_after_claim(self) -> None:
        self.store.snapshots["cnc-01"] = {"payload": {"state": "offline"}}
        self.store.on_claim = lambda: self.store.snapshots.update({"cnc-01": online()})
        self.assertEqual(self.checker.evaluate()["healthy"], 1)
        self.assertIsNone(self.store.alert_state("cnc-01").alert_id)
        self.publish.assert_not_called()

    def test_active_lease_suppresses_overlap_but_an_abandoned_lease_can_retry(self) -> None:
        self.store.snapshots["cnc-01"] = {"payload": {"state": "offline"}}
        reserved = AlertState(revision="first", alert_id="same", lease_until_ms=NOW + LEASE_MS)
        self.store.states["cnc-01"] = reserved
        self.assertEqual(self.checker.evaluate()["alerts_published"], 0)
        self.now += LEASE_MS
        self.assertEqual(self.checker.evaluate()["alerts_published"], 1)
        self.assertEqual(self.publish.call_args.args[1], reserved.alert_id)

    def test_publish_failure_retries_same_id_and_does_not_start_cooldown(self) -> None:
        self.store.snapshots["cnc-01"] = {"payload": {"state": "offline"}}
        self.publish.side_effect = [ConnectionError, None]
        with self.assertRaises(ConnectionError):
            self.checker.evaluate()
        first_id = self.publish.call_args.args[1]
        state = self.store.alert_state("cnc-01")
        self.assertEqual(state, replace(state, last_sent_ms=None, lease_until_ms=0, notified=False))
        self.assertEqual(self.checker.evaluate()["alerts_published"], 1)
        self.assertEqual(self.publish.call_args.args[1], first_id)

    def test_invocation_budget_prevents_new_publish(self) -> None:
        self.store.snapshots["cnc-01"] = {"payload": {"state": "offline"}}
        remaining = Mock(side_effect=[20_000, MIN_PUBLISH_TIME_MS - 1])
        with self.assertRaises(TimeoutError):
            self.checker.evaluate(remaining)
        self.assertEqual(self.store.states, {})
        self.publish.assert_not_called()

    def test_budget_dropped_after_reservation_leaves_recoverable_lease(self) -> None:
        self.store.snapshots["cnc-01"] = {"payload": {"state": "offline"}}
        remaining = Mock(side_effect=[20_000, 15_000, MIN_PUBLISH_TIME_MS - 1])
        with self.assertRaises(TimeoutError):
            self.checker.evaluate(remaining)
        self.publish.assert_not_called()
        reserved = self.store.alert_state("cnc-01")
        self.now = reserved.lease_until_ms
        self.assertEqual(self.checker.evaluate()["alerts_published"], 1)
        self.assertEqual(self.publish.call_args.args[1], reserved.alert_id)

    def test_configuration_rejects_invalid_or_duplicate_ids(self) -> None:
        for machine_ids in ((), ("CNC_01",), ("cnc-01", "cnc-01"), tuple(str(i) for i in range(11))):
            with self.subTest(machine_ids=machine_ids), self.assertRaises(ValueError):
                HealthChecker(self.store, self.publish, machine_ids, 180, 60)

    def test_non_status_snapshots_are_reported_as_invalid(self) -> None:
        self.assertEqual(heartbeat_issue({"payload": {}}, NOW, 180_000), "HEARTBEAT_INVALID")
        self.assertEqual(heartbeat_issue(online(event_time="bad"), NOW, 180_000), "HEARTBEAT_INVALID")


if __name__ == "__main__":
    unittest.main()

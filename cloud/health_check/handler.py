"""Evaluate heartbeats and publish rate-limited operational alerts."""

from collections.abc import Callable
from dataclasses import dataclass, replace
from functools import cache
import logging
import os
from typing import Any, Protocol
from uuid import uuid4

from validation_v1 import InvalidData, now_ms, timestamp_ns, valid_id

LOG = logging.getLogger(__name__)
MISSING = "HEARTBEAT_MISSING"
LEASE_MS = 25_000  # Longer than the scheduled Lambda's 20-second timeout.
MIN_PUBLISH_TIME_MS = 11_000  # One SNS attempt and up to two DynamoDB attempts.


@dataclass(frozen=True)
class AlertState:
    revision: str | None = None
    alert_id: str | None = None
    notified: bool = False
    last_sent_ms: int | None = None
    lease_until_ms: int = 0
    missing_since_ms: int | None = None


class HealthStore(Protocol):
    def status(self, machine_id: str) -> dict | None: ...

    def alert_state(self, machine_id: str) -> AlertState: ...

    def save(self, machine_id: str, previous_revision: str | None, state: AlertState) -> bool: ...


def heartbeat_issue(status: dict | None, checked_ms: int, threshold_ms: int) -> str | None:
    """Consider both broker receipt and device event time for an online heartbeat."""
    if status is None:
        return MISSING
    payload = status.get("payload")
    if not isinstance(payload, dict):
        return "HEARTBEAT_INVALID"
    if payload.get("state") == "offline":
        return "HEARTBEAT_OFFLINE"
    if payload.get("state") != "online":
        return "HEARTBEAT_INVALID"
    try:
        received = timestamp_ns(status.get("received_at_utc"))
        event_time = timestamp_ns(payload.get("event_time_utc"))
    except InvalidData:
        return "HEARTBEAT_INVALID"
    if checked_ms * 1_000_000 - min(received, event_time) >= threshold_ms * 1_000_000:
        return "HEARTBEAT_STALE"
    return None


class HealthChecker:
    def __init__(
        self,
        store: HealthStore,
        publish: Callable[[str, str, str, int], None],
        machine_ids: tuple[str, ...],
        offline_threshold_seconds: int,
        cooldown_seconds: int,
        clock: Callable[[], int] = now_ms,
    ) -> None:
        if (not 1 <= len(machine_ids) <= 10 or not all(map(valid_id, machine_ids))
                or len(set(machine_ids)) != len(machine_ids)):
            raise ValueError("MONITORED_MACHINE_IDS must contain 1–10 unique v1 machine IDs")
        if offline_threshold_seconds < 1 or cooldown_seconds < 0:
            raise ValueError("Invalid heartbeat threshold or alert cooldown")
        self.store = store
        self.publish = publish
        self.machine_ids = machine_ids
        self.threshold_ms = offline_threshold_seconds * 1000
        self.cooldown_ms = cooldown_seconds * 1000
        self.clock = clock

    def _save(self, machine_id: str, state: AlertState, **changes: Any) -> AlertState | None:
        updated = replace(state, revision=uuid4().hex, **changes)
        return updated if self.store.save(machine_id, state.revision, updated) else None

    def _clear_episode(self, machine_id: str, state: AlertState) -> None:
        self._save(machine_id, state, alert_id=None, notified=False, lease_until_ms=0,
                   missing_since_ms=None)

    def _observe(self, machine_id: str) -> tuple[str | None, int]:
        status = self.store.status(machine_id)
        checked_ms = self.clock()
        return heartbeat_issue(status, checked_ms, self.threshold_ms), checked_ms

    def _evaluate_machine(
        self, machine_id: str, require_time: Callable[[int], None]
    ) -> tuple[str | None, bool]:
        state = self.store.alert_state(machine_id)
        reason, now = self._observe(machine_id)
        if state.lease_until_ms > now:
            return reason, False
        if reason is None:
            if state.alert_id is not None or state.missing_since_ms is not None:
                self._clear_episode(machine_id, state)
            return None, False
        if state.notified:
            return reason, False
        if reason == MISSING:
            if state.missing_since_ms is None:
                self._save(machine_id, state, missing_since_ms=now)
                return reason, False
            if now - state.missing_since_ms < self.threshold_ms:
                return reason, False
        if state.last_sent_ms is not None and now - state.last_sent_ms < self.cooldown_ms:
            return reason, False

        require_time(MIN_PUBLISH_TIME_MS)
        alert_id = state.alert_id or uuid4().hex
        claimed = self._save(machine_id, state, alert_id=alert_id, lease_until_ms=now + LEASE_MS)
        if claimed is None:
            return reason, False

        # Another heartbeat may have arrived while the reservation was being written.
        reason, now = self._observe(machine_id)
        if reason is None:
            self._clear_episode(machine_id, claimed)
            return None, False
        if reason == MISSING and claimed.missing_since_ms is None:
            self._save(machine_id, claimed, missing_since_ms=now, lease_until_ms=0)
            return reason, False
        require_time(MIN_PUBLISH_TIME_MS)
        try:
            self.publish(machine_id, alert_id, reason, now)
        except Exception:
            # Preserve the episode ID on retry. A timeout is ambiguous at SNS.
            try:
                self._save(machine_id, claimed, lease_until_ms=0)
            except Exception:
                LOG.warning("Unable to release operational alert reservation for %s", machine_id)
            raise
        if self._save(machine_id, claimed, notified=True, last_sent_ms=self.clock(),
                      lease_until_ms=0) is None:
            raise RuntimeError("Operational alert state changed after publish")
        LOG.info("Published operational heartbeat alert for %s (%s)", machine_id, reason)
        return reason, True

    def evaluate(self, remaining_time_ms: Callable[[], int] | None = None) -> dict[str, int]:
        def require_time(minimum_ms: int) -> None:
            if remaining_time_ms is not None and remaining_time_ms() < minimum_ms:
                raise TimeoutError("Insufficient time to evaluate a heartbeat safely")

        healthy = published = 0
        for machine_id in self.machine_ids:
            require_time(2_000)
            reason, sent = self._evaluate_machine(machine_id, require_time)
            healthy += reason is None
            published += sent
        return {"checked": len(self.machine_ids), "healthy": healthy,
                "unhealthy": len(self.machine_ids) - healthy, "alerts_published": published}


@cache
def _checker() -> HealthChecker:
    import boto3
    from botocore.config import Config

    from health_check.aws import DynamoHealthStore, SnsAlerts

    config = Config(connect_timeout=1, read_timeout=2,
                    retries={"mode": "standard", "total_max_attempts": 2})
    # Let the episode retry explicitly instead of retrying an ambiguous SNS publish in the SDK.
    sns_config = config.merge(Config(retries={"mode": "standard", "total_max_attempts": 1}))
    table = boto3.resource("dynamodb", config=config).Table(os.environ["METADATA_TABLE"])
    sns = boto3.client("sns", config=sns_config)
    return HealthChecker(DynamoHealthStore(table), SnsAlerts(sns, os.environ["ALERT_TOPIC_ARN"]).publish,
                         tuple(os.environ["MONITORED_MACHINE_IDS"].split(",")),
                         int(os.environ["OFFLINE_THRESHOLD_SECONDS"]),
                         int(os.environ["ALERT_COOLDOWN_SECONDS"]))


def lambda_handler(event: dict, context: Any) -> dict[str, int]:
    # Use evaluation time so delayed schedule retries cannot reintroduce old observations.
    return _checker().evaluate(context.get_remaining_time_in_millis)

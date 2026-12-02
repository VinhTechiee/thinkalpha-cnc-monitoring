"""Xác thực, chuẩn hóa và lưu telemetry/status từ IoT Rule."""

from collections.abc import Callable
from datetime import timedelta
from functools import cache
import json
import logging
import os
import re
from typing import Any, Protocol

from api_index import telemetry_order
from telemetry_processor.aws import (DEFAULT_MAX_FUTURE_CLOCK_SKEW_SECONDS, NANOSECONDS_PER_SECOND,
                                     EventTables, is_legacy_future_status, status_ordering)
from validation_v1 import EPOCH, InvalidData, check, dynamo_number, finite_number, now_ms, timestamp_ns, uint, valid_id

LOG = logging.getLogger(__name__)
TOPIC = re.compile(r"thinkalpha/([a-z0-9-]{1,64})/(telemetry|status)")
FEATURE = re.compile(r"[A-Za-z][A-Za-z0-9_]{0,63}")
FLAG = re.compile(r"[A-Za-z0-9_-]{1,64}")
DEFAULT_EVENT_RETENTION_DAYS = 30


class EventStore(Protocol):
    """Kho lịch sử và ảnh chụp trạng thái máy."""

    def insert_or_get(self, item: dict[str, Any]) -> dict[str, Any]: ...
    def apply_status(self, item: dict[str, Any]) -> None: ...


def normalize(event: Any, clock: Callable[[], int], *,
              max_future_clock_skew_seconds: int = DEFAULT_MAX_FUTURE_CLOCK_SKEW_SECONDS,
              event_retention_days: int = DEFAULT_EVENT_RETENTION_DAYS) -> dict[str, Any]:
    """Chuyển sự kiện IoT thành item DynamoDB theo hợp đồng v1."""
    check(isinstance(event, dict), "MQTT_EVENT")
    topic = event.get("ta_topic")
    match = TOPIC.fullmatch(topic) if isinstance(topic, str) else None
    check(match and match[1] == event.get("machine_id"), "MQTT_TOPIC")
    machine_id, kind = match.groups()
    event_id = event.get("event_id")
    check(type(event.get("schema_version")) is int and event["schema_version"] == 1
          and valid_id(event_id), "MQTT_SCHEMA")
    invoked_at = clock()
    received = event.get("ta_received_ms")
    if received is None:
        received = invoked_at
    check(uint(received) and received < 253402300800000, "MQTT_RECEIVED_TIME")
    received_at = (EPOCH + timedelta(milliseconds=received)).isoformat(timespec="milliseconds")
    received_at = received_at.removesuffix("+00:00") + "Z"
    original = {key: value for key, value in event.items() if key not in ("ta_topic", "ta_received_ms")}
    try:
        encoded = json.dumps(original, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
        check(len(encoded.encode("utf-8")) <= 5120, "MQTT_SIZE")
    except InvalidData:
        raise
    except (ValueError, TypeError, RecursionError):
        raise InvalidData("MQTT_PAYLOAD") from None

    event_time = event.get("event_time_utc")
    payload = {"schema_version": 1, "machine_id": machine_id, "event_id": event_id,
               "event_time_utc": event_time}
    item = {"pk": f"MACHINE#{machine_id}", "sk": f"EVENT#{event_id}", "kind": kind,
            "payload": payload, "received_at_utc": received_at,
            "expires_at": received // 1000 + event_retention_days * 86_400}

    if kind == "telemetry":
        item["telemetry_order"] = telemetry_order(timestamp_ns(event_time), event_id)
        start = timestamp_ns(event.get("window_start_utc"))
        end = timestamp_ns(event.get("window_end_utc"))
        ids = ("experiment_id", "stream_id", "feature_config_id")
        check(start < end and all(valid_id(event.get(field)) for field in ids)
              and uint(event.get("block_seq")), "TELEMETRY_METADATA")
        features = event.get("features")
        check(isinstance(features, dict), "FEATURES")
        normalized_features = {}
        for name, value in features.items():
            check(isinstance(name, str) and FEATURE.fullmatch(name) and finite_number(value), "FEATURES")
            normalized_features[name] = dynamo_number(value, "FEATURES")
        flags = event.get("quality_flags")
        check(isinstance(flags, list)
              and all(isinstance(flag, str) and FLAG.fullmatch(flag) for flag in flags), "QUALITY_FLAGS")
        for field in (*ids, "block_seq", "window_start_utc", "window_end_utc"):
            payload[field] = event[field]
        payload.update(features=normalized_features, quality_flags=flags)
    else:
        state = event.get("state")
        version = event.get("agent_version")
        check(state in ("online", "offline") and uint(event.get("backlog_blocks"))
              and uint(event.get("disk_free_bytes")) and isinstance(version, str)
              and re.fullmatch(r"[A-Za-z0-9.+-]{1,64}", version), "STATUS_METADATA")
        check("event_time_utc" in event, "TIMESTAMP")
        received_ns = received * 1_000_000
        skew_ns = max_future_clock_skew_seconds * NANOSECONDS_PER_SECOND
        check(received_ns <= invoked_at * 1_000_000 + skew_ns, "MQTT_RECEIVED_TIME")
        effective_ns = received_ns if event_time is None and state == "offline" else timestamp_ns(event_time)
        check(effective_ns <= received_ns + skew_ns, "STATUS_FUTURE_TIME")
        item.update(ordering=status_ordering(effective_ns), clock_guarded=True)
        for field in ("state", "backlog_blocks", "disk_free_bytes", "agent_version"):
            payload[field] = event[field]
    return item


class TelemetryProcessor:
    """Chỉ cập nhật trạng thái từ một bản ghi lịch sử đã được lưu."""

    def __init__(self, events: EventStore, clock: Callable[[], int] = now_ms, *,
                 max_future_clock_skew_seconds: int = DEFAULT_MAX_FUTURE_CLOCK_SKEW_SECONDS,
                 event_retention_days: int = DEFAULT_EVENT_RETENTION_DAYS) -> None:
        self.events = events
        self.clock = clock
        self.max_future_clock_skew_seconds = max_future_clock_skew_seconds
        self.event_retention_days = event_retention_days

    def handle(self, event: Any) -> dict[str, Any]:
        """Từ chối payload lỗi và để lỗi hạ tầng được retry."""
        try:
            item = normalize(event, self.clock, max_future_clock_skew_seconds=self.max_future_clock_skew_seconds,
                             event_retention_days=self.event_retention_days)
        except InvalidData as error:
            LOG.warning("MQTT rejected: %s", error)
            return {"accepted": False, "reason": str(error)}

        saved = self.events.insert_or_get(item)
        if saved["kind"] != item["kind"] or saved["payload"] != item["payload"]:
            LOG.warning("MQTT rejected: EVENT_ID_CONFLICT")
            return {"accepted": False, "reason": "EVENT_ID_CONFLICT"}
        if saved["kind"] == "status":
            if is_legacy_future_status(saved, self.max_future_clock_skew_seconds):
                LOG.warning("MQTT rejected: STATUS_FUTURE_TIME")
                return {"accepted": False, "reason": "STATUS_FUTURE_TIME"}
            self.events.apply_status({**saved, "clock_guarded": True})
        return {"accepted": True}


@cache
def _processor() -> TelemetryProcessor:
    import boto3

    dynamodb = boto3.resource("dynamodb")
    skew = int(os.environ.get("MAX_FUTURE_CLOCK_SKEW_SECONDS", str(DEFAULT_MAX_FUTURE_CLOCK_SKEW_SECONDS)))
    retention = int(os.environ.get("EVENT_RETENTION_DAYS", str(DEFAULT_EVENT_RETENTION_DAYS)))
    tables = EventTables(dynamodb.Table(os.environ["EVENT_TABLE"]), dynamodb.Table(os.environ["METADATA_TABLE"]),
                         max_future_clock_skew_seconds=skew)
    return TelemetryProcessor(tables, max_future_clock_skew_seconds=skew, event_retention_days=retention)


def lambda_handler(event: Any, context: Any) -> dict[str, Any]:
    """Điểm vào Lambda cho IoT Rule."""
    return _processor().handle(event)

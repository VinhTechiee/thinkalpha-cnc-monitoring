"""Kiểm thử cục bộ, không cần credentials hoặc kết nối AWS."""

from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from hashlib import sha256
import json
from pathlib import Path
from threading import Lock
from types import SimpleNamespace
import unittest
from unittest.mock import Mock
from urllib.parse import quote

from raw_processor.aws import BlockTable
from raw_processor.handler import RawProcessor
from telemetry_processor.aws import EventTables, status_ordering
from telemetry_processor.handler import TelemetryProcessor, normalize
from validation_v1 import timestamp_ns

FIXTURES = Path(__file__).parent / "fixtures"
RAW = (FIXTURES / "block.csv").read_bytes()
MANIFEST_BYTES = (FIXTURES / "manifest.json").read_bytes()
MANIFEST = json.loads(MANIFEST_BYTES)
BUCKET = "test-bucket"
KEY = "manifests/v1/cnc-01/exp-001/sync-01/0.json"
SUCCESS = {"batchItemFailures": []}


def message(message_id: str, key: str = KEY) -> dict:
    return {"messageId": message_id, "body": json.dumps({"Records": [{
        "eventSource": "aws:s3", "eventName": "ObjectCreated:Put",
        "s3": {"bucket": {"name": BUCKET}, "object": {"key": quote(key, safe=""), "versionId": "v1"}},
    }]})}


def failed(message_id: str) -> dict:
    return {"batchItemFailures": [{"itemIdentifier": message_id}]}


class MemoryBlocks:
    def __init__(self) -> None:
        self.items = {}
        self.lock = Lock()
        self.fail_finish = False

    def claim(self, key: dict, digest: str, token: str, now: int) -> str:
        with self.lock:
            block = self.items.get(key["sk"])
            if block:
                if block["digest"] != digest:
                    return "BLOCK_CONFLICT"
                if block["state"] != "PROCESSING":
                    return "done"
                if block.get("token"):
                    return "LEASE_BUSY"
            self.items[key["sk"]] = {"digest": digest, "token": token, "state": "PROCESSING"}
            return "acquired"

    def finish(self, key: dict, token: str, manifest: dict, state: str, reason: str | None) -> None:
        block = self.items[key["sk"]]
        if block["token"] != token:
            raise AssertionError("Lease token mismatch")
        if self.fail_finish:
            self.fail_finish = False
            raise OSError("Temporary write failure")
        block.update(state=state, reason=reason, manifest=manifest)

    def release(self, key: dict, token: str) -> None:
        block = self.items[key["sk"]]
        if block.get("token") == token:
            del block["token"]


class RawTests(unittest.TestCase):
    def setUp(self) -> None:
        self.objects = {KEY: MANIFEST_BYTES, MANIFEST["raw_key"]: RAW}
        self.blocks = MemoryBlocks()
        self.raw_reads = 0
        self.processor = RawProcessor(BUCKET, self.read, self.blocks, {
            "synthetic-v1": {"sample_rate_hz": 1000, "tolerance_ns": 0,
                             "channels": list(MANIFEST["channel_units"]), "acoustic_unit": "V"},
        })

    def read(self, key: str, limit: int, version: str | None) -> bytes:
        if key.startswith("raw/"):
            self.raw_reads += 1
            self.assertIsNone(version)
        else:
            self.assertEqual(version, "v1")
        return self.objects[key]

    def run_batch(self, *messages: dict) -> dict:
        return self.processor.handle({"Records": messages})

    def assert_rejected(self, manifest: dict, reason: str) -> None:
        self.objects[KEY] = json.dumps(manifest).encode()
        self.assertEqual(self.run_batch(message("bad")), SUCCESS)
        self.assertEqual(self.blocks.items[0]["state"], "REJECTED")
        self.assertEqual(self.blocks.items[0]["reason"], reason)

    def test_valid_manifest_and_concurrent_duplicate(self) -> None:
        with ThreadPoolExecutor(max_workers=2) as executor:
            a = executor.submit(self.run_batch, message("a"))
            b = executor.submit(self.run_batch, message("b"))
            self.assertIn(SUCCESS, [a.result(), b.result()])
        self.assertEqual(self.run_batch(message("retry")), SUCCESS)
        self.assertEqual(self.blocks.items[0]["state"], "COMPLETE")
        self.assertEqual(self.raw_reads, 1)

    def test_invalid_checksum(self) -> None:
        self.assert_rejected({**MANIFEST, "raw_sha256": "0" * 64}, "RAW_CHECKSUM")

    def test_invalid_size(self) -> None:
        self.assert_rejected({**MANIFEST, "raw_bytes": len(RAW) + 1}, "RAW_SIZE")

    def test_invalid_record_count(self) -> None:
        self.assert_rejected({**MANIFEST, "sample_count": 3, "last_sample_seq": 2}, "RECORD_COUNT")

    def test_invalid_csv_timestamp(self) -> None:
        invalid = RAW.replace(b"2026-11-09", b"2026-02-30", 1)
        self.objects[MANIFEST["raw_key"]] = invalid
        self.assert_rejected({**MANIFEST, "raw_sha256": sha256(invalid).hexdigest()}, "TIMESTAMP")

    def test_missing_manifest_and_partial_batch_failure(self) -> None:
        missing = KEY.replace("/0.json", "/1.json")
        self.assertEqual(self.run_batch(message("missing", missing), message("ok")), failed("missing"))
        self.assertEqual(self.blocks.items[0]["state"], "COMPLETE")

    def test_low_time_retries_only_work_not_started(self) -> None:
        context = Mock()
        context.get_remaining_time_in_millis.side_effect = (60_000, 10_000)
        event = {"Records": [message("ok"), message("deferred")]}
        self.assertEqual(self.processor.handle(event, context), failed("deferred"))
        self.assertEqual(self.blocks.items[0]["state"], "COMPLETE")
        self.assertEqual(self.raw_reads, 1)

    def test_missing_raw_then_failed_completion_then_retry(self) -> None:
        del self.objects[MANIFEST["raw_key"]]
        retry = message("retry")
        self.assertEqual(self.run_batch(retry), failed("retry"))
        self.objects[MANIFEST["raw_key"]] = RAW
        self.blocks.fail_finish = True
        self.assertEqual(self.run_batch(retry), failed("retry"))
        self.assertEqual(self.run_batch(retry), SUCCESS)
        self.assertEqual(self.blocks.items[0]["state"], "COMPLETE")

    def test_blocks_out_of_order(self) -> None:
        key = KEY.replace("/0.json", "/1.json")
        raw_key = MANIFEST["raw_key"].replace("/0.csv", "/1.csv")
        second = RAW.replace(b"\n0,", b"\n2,").replace(b"\n1,", b"\n3,")
        second = second.replace(b".000000000Z", b".002000000Z").replace(b".001000000Z", b".003000000Z")
        manifest = {**MANIFEST, "block_seq": 1, "first_sample_seq": 2, "last_sample_seq": 3,
                    "start_utc": "2026-11-09T01:00:00.002000000Z",
                    "end_utc": "2026-11-09T01:00:00.003000000Z",
                    "raw_key": raw_key, "raw_bytes": len(second), "raw_sha256": sha256(second).hexdigest()}
        self.objects.update({key: json.dumps(manifest).encode(), raw_key: second})
        self.assertEqual(self.run_batch(message("later", key), message("earlier")), SUCCESS)
        self.assertEqual([block["state"] for block in self.blocks.items.values()], ["COMPLETE", "COMPLETE"])

    def test_invalid_manifest_units_never_claim_lease(self) -> None:
        manifest = {**MANIFEST, "channel_units": {**MANIFEST["channel_units"], "Fx": "kg"}}
        self.objects[KEY] = json.dumps(manifest).encode()
        self.assertEqual(self.run_batch(message("bad-units")), failed("bad-units"))
        self.assertFalse(self.blocks.items)

    def test_unstorable_manifest_numbers_never_claim_lease(self) -> None:
        for fields in ({"spindle_speed": 1e200}, {"more": {"value": [10**38 + 1]}}, {"more": 1e-150}):
            with self.subTest(fields=fields):
                self.objects[KEY] = json.dumps({**MANIFEST, **fields}).encode()
                self.assertEqual(self.run_batch(message("bad-number")), failed("bad-number"))
                self.assertFalse(self.blocks.items)
                self.assertEqual(self.raw_reads, 0)

    def test_exact_manifest_numbers_are_preserved_at_storage_boundary(self) -> None:
        manifest = MANIFEST_BYTES.rstrip()[:-1] + b', "more": [1e125, 1e-130, 0.1234567890123456789]}'
        self.objects[KEY] = manifest
        self.assertEqual(self.run_batch(message("precise")), SUCCESS)
        self.assertEqual(self.blocks.items[0]["manifest"]["more"], [
            Decimal("1e125"), Decimal("1e-130"), Decimal("0.1234567890123456789"),
        ])

    def test_changed_manifest_same_block_conflicts(self) -> None:
        self.assertEqual(self.run_batch(message("original")), SUCCESS)
        self.objects[KEY] = json.dumps({**MANIFEST, "tool_id": "tool-08"}).encode()
        self.assertEqual(self.run_batch(message("conflict")), failed("conflict"))
        self.assertEqual(self.raw_reads, 1)


TELEMETRY = {
    "ta_topic": "thinkalpha/cnc-01/telemetry", "schema_version": 1, "machine_id": "cnc-01",
    "event_id": "t-0001", "event_time_utc": "2026-11-09T01:00:01Z", "experiment_id": "exp-001",
    "stream_id": "sync-01", "block_seq": 0, "window_start_utc": "2026-11-09T01:00:00Z",
    "window_end_utc": "2026-11-09T01:00:01Z", "feature_config_id": "baseline-v1",
    "features": {"Fx_rms": 12.75}, "quality_flags": [],
}
STATUS = {
    "ta_topic": "thinkalpha/cnc-01/status", "schema_version": 1, "machine_id": "cnc-01",
    "event_id": "s-0001", "event_time_utc": "2026-11-09T01:00:01.000000001Z",
    "ta_received_ms": 1794186000000,
    "state": "online", "backlog_blocks": 0, "disk_free_bytes": 50000, "agent_version": "0.1.0",
}
STATUS_RECEIVED_MS = STATUS["ta_received_ms"]


def telemetry_clock() -> int:
    return STATUS_RECEIVED_MS + 120_000


class MemoryEvents:
    def __init__(self) -> None:
        self.history = {}
        self.current = None
        self.fail = False

    def insert_or_get(self, item: dict) -> dict:
        return self.history.setdefault(item["sk"], item)

    def apply_status(self, item: dict) -> None:
        if self.fail:
            self.fail = False
            raise OSError("Temporary write failure")
        if self.current is None or self.current["ordering"] < item["ordering"]:
            self.current = item


class TelemetryTests(unittest.TestCase):
    def test_duplicates_and_malformed_payloads(self) -> None:
        store = MemoryEvents()
        handle = TelemetryProcessor(store).handle
        self.assertEqual(handle(TELEMETRY), {"accepted": True})
        self.assertEqual(handle(TELEMETRY), {"accepted": True})
        self.assertEqual(handle({**TELEMETRY, "machine_id": "other"})["reason"], "MQTT_TOPIC")
        self.assertEqual(handle({**TELEMETRY, "event_time_utc": "2026-02-30T01:00:00Z"})["reason"], "TIMESTAMP")
        self.assertEqual(handle({**TELEMETRY, "features": {"Fx_rms": 50}})["reason"], "EVENT_ID_CONFLICT")
        self.assertEqual(len(store.history), 1)

    def test_retry_after_insert_and_out_of_order_status(self) -> None:
        store = MemoryEvents()
        store.fail = True
        handle = TelemetryProcessor(store, telemetry_clock).handle
        with self.assertRaises(OSError):
            handle(STATUS)
        handle(STATUS)
        handle({**STATUS, "event_id": "s-older", "event_time_utc": "2026-11-09T01:00:01Z"})
        self.assertEqual(store.current["payload"]["event_id"], "s-0001")
        offline = {**STATUS, "event_id": "s-lwt", "state": "offline", "event_time_utc": None,
                   "ta_received_ms": 1794186060000}
        handle(offline)
        handle({**offline, "ta_received_ms": offline["ta_received_ms"] + 60000})
        self.assertEqual(store.current["payload"]["state"], "offline")
        self.assertEqual(store.current["received_at_utc"], "2026-11-09T01:01:00.000Z")

    def test_status_clock_bound_and_future_receipt_rejected_before_write(self) -> None:
        store = MemoryEvents()
        handle = TelemetryProcessor(store, lambda: STATUS_RECEIVED_MS).handle
        self.assertEqual(handle({**STATUS, "event_time_utc": "2026-11-09T01:00:05.000000001Z"}),
                         {"accepted": False, "reason": "STATUS_FUTURE_TIME"})
        self.assertEqual(handle({**STATUS, "ta_received_ms": STATUS_RECEIVED_MS + 10_000}),
                         {"accepted": False, "reason": "MQTT_RECEIVED_TIME"})
        self.assertFalse(store.history)
        self.assertIsNone(store.current)
        self.assertEqual(handle({**STATUS, "event_time_utc": "2026-11-09T01:00:05Z"}), {"accepted": True})

    def test_event_retention_uses_first_receipt_on_duplicate(self) -> None:
        store = MemoryEvents()
        handle = TelemetryProcessor(store, telemetry_clock, event_retention_days=2).handle
        self.assertEqual(handle(STATUS), {"accepted": True})
        self.assertEqual(handle({**STATUS, "ta_received_ms": STATUS_RECEIVED_MS + 60_000}), {"accepted": True})
        event = store.history["EVENT#s-0001"]
        self.assertEqual(event["expires_at"], STATUS_RECEIVED_MS // 1000 + 2 * 86_400)
        self.assertEqual(event["received_at_utc"], "2026-11-09T01:00:00.000Z")

    def test_retry_does_not_project_future_legacy_history(self) -> None:
        store = MemoryEvents()
        legacy = normalize(STATUS, telemetry_clock)
        del legacy["clock_guarded"]
        legacy["received_at_utc"] = "2026-11-09T00:00:00Z"
        store.history[legacy["sk"]] = legacy
        handle = TelemetryProcessor(store, telemetry_clock).handle
        self.assertEqual(handle(STATUS), {"accepted": False, "reason": "STATUS_FUTURE_TIME"})
        self.assertIsNone(store.current)
        self.assertEqual(handle({**STATUS, "event_id": "s-new"}), {"accepted": True})
        self.assertEqual(store.current["payload"]["event_id"], "s-new")


class ConditionalCheckFailed(Exception):
    pass


def table_mock() -> Mock:
    exceptions = SimpleNamespace(ConditionalCheckFailedException=ConditionalCheckFailed)
    return Mock(meta=SimpleNamespace(client=SimpleNamespace(exceptions=exceptions)))


class AdapterTests(unittest.TestCase):
    def test_claim_conditional_failure_distinguishes_duplicate_busy_and_conflict(self) -> None:
        table = table_mock()
        table.update_item.side_effect = ConditionalCheckFailed
        store = BlockTable(table)
        key = {"pk": "a", "sk": 0}
        for digest, state, expected in (
            ("hash", "COMPLETE", "done"), ("hash", "REJECTED", "done"),
            ("hash", "PROCESSING", "LEASE_BUSY"), ("other", "COMPLETE", "BLOCK_CONFLICT"),
        ):
            with self.subTest(state=state, digest=digest):
                table.get_item.return_value = {"Item": {"digest": digest, "state": state}}
                self.assertEqual(store.claim(key, "hash", "token", 100), expected)
                table.get_item.assert_called_with(Key=key, ConsistentRead=True)
        values = table.update_item.call_args.kwargs["ExpressionAttributeValues"]
        self.assertEqual(values[":until"], 65100)

    def test_lost_lease_prevents_finish_but_release_is_safe(self) -> None:
        table = table_mock()
        table.update_item.side_effect = ConditionalCheckFailed
        store = BlockTable(table)
        key = {"pk": "a", "sk": 0}
        with self.assertRaises(ConditionalCheckFailed):
            store.finish(key, "old-token", MANIFEST, "COMPLETE", None)
        store.release(key, "old-token")
        for call in table.update_item.call_args_list:
            self.assertEqual(call.kwargs["ConditionExpression"], "lease_token = :token")

    def test_lease_covers_configured_lambda_timeout(self) -> None:
        table = table_mock()
        store = BlockTable(table, lambda_timeout_seconds=120)
        self.assertEqual(store.claim({"pk": "a", "sk": 0}, "hash", "token", 100), "acquired")
        self.assertEqual(table.update_item.call_args.kwargs["ExpressionAttributeValues"][":until"], 125100)

    def test_conditional_status_failure_is_safe_and_duplicate_reads_existing_event(self) -> None:
        history, metadata = table_mock(), table_mock()
        history.put_item.side_effect = ConditionalCheckFailed
        metadata.put_item.side_effect = ConditionalCheckFailed
        metadata.get_item.return_value = {}
        item = {"pk": "MACHINE#cnc-01", "sk": "EVENT#s-0001", "ordering": "123"}
        history.get_item.return_value = {"Item": item}
        store = EventTables(history, metadata)
        self.assertEqual(store.insert_or_get(item), item)
        history.get_item.assert_called_once_with(Key={"pk": item["pk"], "sk": item["sk"]}, ConsistentRead=True)
        store.apply_status(item)
        self.assertIn("#order < :order", metadata.put_item.call_args.kwargs["ConditionExpression"])

    def test_recover_poisoned_legacy_status_without_copying_event_ttl(self) -> None:
        history, metadata = table_mock(), table_mock()
        metadata.put_item.side_effect = [ConditionalCheckFailed, {}]
        previous = {"ordering": status_ordering(timestamp_ns("2099-01-01T00:00:00Z")),
                    "received_at_utc": "2026-11-09T01:00:00.000Z"}
        metadata.get_item.return_value = {"Item": previous}
        item = normalize(STATUS, telemetry_clock)
        EventTables(history, metadata).apply_status(item)
        metadata.get_item.assert_called_once_with(Key={"pk": item["pk"], "sk": "STATUS"}, ConsistentRead=True)
        retry = metadata.put_item.call_args.kwargs
        self.assertNotIn("expires_at", retry["Item"])
        self.assertIn("#order < :order", retry["ConditionExpression"])
        self.assertIn("attribute_not_exists(#guard) AND #order = :old AND #receipt = :receipt",
                      retry["ConditionExpression"])
        self.assertEqual(retry["ExpressionAttributeValues"][":old"], previous["ordering"])

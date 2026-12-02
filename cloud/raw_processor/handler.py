"""Luồng xử lý SQS/S3 và điểm vào Lambda của raw processor."""

from collections.abc import Callable
from decimal import Decimal, InvalidOperation
from functools import cache
from hashlib import sha256
import json
import logging
import os
import re
from typing import Any, Protocol
from urllib.parse import unquote_plus
from uuid import uuid4

from raw_processor.validation import MAX_MANIFEST, MAX_RAW, manifest_for_storage, validate_csv, validate_manifest
from validation_v1 import InvalidData, check, now_ms

LOG = logging.getLogger(__name__)
MANIFEST_KEY = re.compile(r"manifests/v1/(?:[a-z0-9-]{1,64}/){3}(?:0|[1-9][0-9]*)\.json")
MIN_RECORD_TIME_MS = 15_000


class BlockStore(Protocol):
    """Kho lease và trạng thái block dùng bởi bộ xử lý."""

    def claim(self, key: dict, digest: str, token: str, now: int) -> str: ...
    def finish(self, key: dict, token: str, manifest: dict, state: str, reason: str | None) -> None: ...
    def release(self, key: dict, token: str) -> None: ...


def _parse_json(data: bytes | str) -> Any:
    def reject_constant(_: str) -> None:
        raise InvalidData("INVALID_JSON")

    try:
        # Giải mã UTF-8 rõ ràng để không tự nhận BOM hay UTF-16.
        return json.loads(data.decode("utf-8") if isinstance(data, bytes) else data,
                          parse_float=Decimal, parse_constant=reject_constant)
    except (ValueError, TypeError, RecursionError, InvalidOperation):
        raise InvalidData("INVALID_JSON") from None


class RawProcessor:
    """Xác thực mỗi block và trả lỗi theo từng bản tin SQS."""

    def __init__(self, bucket: str, get_object: Callable[[str, int, str | None], bytes],
                 blocks: BlockStore, configs: dict, clock: Callable[[], int] = now_ms) -> None:
        self.bucket = bucket
        self.get_object = get_object
        self.blocks = blocks
        self.configs = configs
        self.clock = clock

    def process_notification(self, record: dict[str, Any]) -> None:
        """Đọc manifest, lấy lease và ghi kết quả kiểm tra CSV."""
        check(record.get("eventSource") == "aws:s3"
              and isinstance(record.get("eventName"), str)
              and record["eventName"].startswith("ObjectCreated:")
              and record["s3"]["bucket"]["name"] == self.bucket, "S3_EVENT")
        source = record["s3"]["object"]
        object_key = unquote_plus(source["key"], errors="strict")
        check(MANIFEST_KEY.fullmatch(object_key), "MANIFEST_KEY")
        manifest_bytes = self.get_object(object_key, MAX_MANIFEST, source.get("versionId"))
        manifest = _parse_json(manifest_bytes)
        sampling = validate_manifest(manifest, object_key, self.configs)
        stored_manifest = manifest_for_storage(manifest)
        partition = "#".join(manifest[field] for field in ("machine_id", "experiment_id", "stream_id"))
        key = {"pk": partition, "sk": manifest["block_seq"]}
        token = str(uuid4())
        outcome = self.blocks.claim(key, sha256(manifest_bytes).hexdigest(), token, self.clock())
        if outcome == "done":
            return
        if outcome != "acquired":
            raise InvalidData(outcome)

        # Lỗi dữ liệu CSV là kết quả cuối. Lỗi đọc/ghi hạ tầng phải được retry.
        try:
            reason = None
            try:
                raw = self.get_object(manifest["raw_key"], MAX_RAW, None)
                validate_csv(raw, manifest, sampling)
            except InvalidData as error:
                reason = str(error)
            self.blocks.finish(key, token, stored_manifest, "REJECTED" if reason else "COMPLETE", reason)
            if reason:
                LOG.warning("Block rejected: %s", reason)
        except Exception:
            try:
                self.blocks.release(key, token)
            except Exception as error:
                LOG.warning("LEASE_RELEASE_FAILED: %s", type(error).__name__)
            raise

    def handle(self, event: dict[str, Any], context: Any = None) -> dict[str, list[dict[str, str]]]:
        """Trả ReportBatchItemFailures cho bản tin lỗi hoặc chưa xử lý."""
        failures = []
        for message in event["Records"]:
            try:
                body = _parse_json(message["body"])
                check(isinstance(body, dict), "SQS_BODY")
                if body.get("Event") == "s3:TestEvent" and body.get("Bucket") == self.bucket:
                    continue
                records = body.get("Records")
                check(isinstance(records, list) and records, "SQS_BODY")
                for record in records:
                    if context is not None and context.get_remaining_time_in_millis() < MIN_RECORD_TIME_MS:
                        raise InvalidData("INVOCATION_TIME_LOW")
                    self.process_notification(record)
            except Exception as error:
                # Chỉ ghi mã lỗi hoặc lớp exception, tránh log payload và nội dung SDK.
                code = str(error) if isinstance(error, InvalidData) else type(error).__name__
                LOG.warning("SQS message %s failed: %s", message["messageId"], code)
                failures.append({"itemIdentifier": message["messageId"]})
        return {"batchItemFailures": failures}


@cache
def _processor() -> RawProcessor:
    import boto3
    from botocore.config import Config
    from raw_processor.aws import BlockTable, S3Objects

    config = Config(connect_timeout=3, read_timeout=8,
                    retries={"mode": "standard", "total_max_attempts": 2})
    objects = S3Objects(boto3.client("s3", config=config), os.environ["DATA_BUCKET"])
    table = boto3.resource("dynamodb", config=config).Table(os.environ["BLOCK_TABLE"])
    timeout = int(os.environ.get("RAW_LAMBDA_TIMEOUT_SECONDS", "60"))
    return RawProcessor(objects.bucket, objects.read, BlockTable(table, lambda_timeout_seconds=timeout),
                        json.loads(os.environ["DAQ_CONFIGS"], parse_float=Decimal))


def lambda_handler(event: dict[str, Any], context: Any) -> dict[str, list[dict[str, str]]]:
    """Điểm vào Lambda, dùng lại client trong môi trường đang chạy."""
    return _processor().handle(event, context)

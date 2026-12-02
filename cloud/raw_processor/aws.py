"""Các thao tác boto3 của raw processor."""

from typing import Any

from api_index import block_index_fields
from validation_v1 import InvalidData


class S3Objects:
    """Đọc đối tượng với giới hạn kích thước và đóng stream khi xong."""

    def __init__(self, client: Any, bucket: str) -> None:
        self.client = client
        self.bucket = bucket

    def read(self, key: str, max_bytes: int, version: str | None) -> bytes:
        """Đọc đúng phiên bản nếu S3 event có versionId."""
        args = {"Bucket": self.bucket, "Key": key}
        if version is not None:
            args["VersionId"] = version
        response = self.client.get_object(**args)
        body = response["Body"]
        try:
            length = response["ContentLength"]
            if length > max_bytes:
                raise InvalidData("OBJECT_TOO_LARGE")
            data = body.read(max_bytes + 1)
            if len(data) > max_bytes:
                raise InvalidData("OBJECT_TOO_LARGE")
            if len(data) != length:
                raise OSError("INCOMPLETE_S3_READ")
            return data
        finally:
            body.close()


class BlockTable:
    """Lease có token bảo vệ việc ghi kết quả từ worker cũ."""

    def __init__(self, table: Any, *, lambda_timeout_seconds: int = 60) -> None:
        self.table = table
        self.lease_ms = (lambda_timeout_seconds + 5) * 1000
        self.condition_failed = table.meta.client.exceptions.ConditionalCheckFailedException

    def claim(self, key: dict, digest: str, token: str, now: int) -> str:
        """Tạo lease mới hoặc nhận lại lease đã hết hạn cho cùng manifest."""
        try:
            self.table.update_item(
                Key=key,
                ConditionExpression=(
                    "attribute_not_exists(pk) OR "
                    "(#digest = :digest AND #state = :working AND lease_until <= :now)"
                ),
                UpdateExpression=(
                    "SET #digest = :digest, #state = :working, lease_until = :until, lease_token = :token"
                ),
                ExpressionAttributeNames={"#state": "state", "#digest": "digest"},
                ExpressionAttributeValues={":digest": digest, ":working": "PROCESSING",
                                           ":now": now, ":until": now + self.lease_ms, ":token": token},
            )
        except self.condition_failed:
            # Đọc nhất quán để phân biệt duplicate đã xong, lease bận và xung đột.
            item = self.table.get_item(Key=key, ConsistentRead=True).get("Item")
            if item is None:
                return "LEASE_BUSY"
            if item.get("digest") != digest:
                return "BLOCK_CONFLICT"
            return "done" if item.get("state") in ("COMPLETE", "REJECTED") else "LEASE_BUSY"
        return "acquired"

    def finish(self, key: dict, token: str, manifest: dict, state: str, reason: str | None) -> None:
        """Chốt trạng thái nếu token của worker vẫn đang sở hữu block."""
        values = {":token": token, ":state": state, ":manifest": manifest}
        names = {"#state": "state", "#manifest": "manifest"}
        updates = "SET #state = :state, #manifest = :manifest"
        if state == "COMPLETE":
            fields = block_index_fields(manifest)
            values.update({f":{field}": value for field, value in fields.items()})
            updates += ", experiment_pk = :experiment_pk, experiment_order = :experiment_order"
        if reason is not None:
            names["#reason"] = "reason"
            values[":reason"] = reason
            updates += ", #reason = :reason"
        self.table.update_item(
            Key=key, ConditionExpression="lease_token = :token",
            UpdateExpression=updates + " REMOVE lease_token, lease_until",
            ExpressionAttributeNames=names, ExpressionAttributeValues=values,
        )

    def release(self, key: dict, token: str) -> None:
        """Cho phép retry ngay nếu lease vẫn thuộc worker này."""
        try:
            self.table.update_item(
                Key=key, ConditionExpression="lease_token = :token",
                UpdateExpression="SET lease_until = :expired REMOVE lease_token",
                ExpressionAttributeValues={":token": token, ":expired": 0},
            )
        except self.condition_failed:
            # Lease đã được chốt hoặc thuộc worker khác.
            pass

"""Các phép ghi có điều kiện của telemetry processor."""

from typing import Any

from validation_v1 import InvalidData, timestamp_ns

DEFAULT_MAX_FUTURE_CLOCK_SKEW_SECONDS = 5
NANOSECONDS_PER_SECOND = 1_000_000_000


def status_ordering(timestamp: int) -> str:
    """Keep the existing lexically sortable nanosecond representation."""
    return f"{timestamp + 10**20:021d}"


def is_legacy_future_status(item: dict[str, Any], max_future_clock_skew_seconds: int) -> bool:
    """Only repair previously unguarded rows whose original receipt proves excess skew."""
    ordering = item.get("ordering")
    if item.get("clock_guarded") or not isinstance(ordering, str):
        return False
    try:
        received = timestamp_ns(item.get("received_at_utc"))
    except InvalidData:
        return False
    limit = status_ordering(received + max_future_clock_skew_seconds * NANOSECONDS_PER_SECOND)
    return len(ordering) == len(limit) and ordering.isascii() and ordering.isdigit() and ordering > limit


class EventTables:
    """Lưu lịch sử sự kiện và trạng thái mới nhất trên hai bảng."""

    def __init__(self, events: Any, metadata: Any, *,
                 max_future_clock_skew_seconds: int = DEFAULT_MAX_FUTURE_CLOCK_SKEW_SECONDS) -> None:
        self.events = events
        self.metadata = metadata
        self.max_future_clock_skew_seconds = max_future_clock_skew_seconds

    def insert_or_get(self, item: dict[str, Any]) -> dict[str, Any]:
        """Chèn đúng một lần hoặc đọc bản ghi trước đó khi trùng ID."""
        try:
            self.events.put_item(Item=item, ConditionExpression="attribute_not_exists(pk)")
        except self.events.meta.client.exceptions.ConditionalCheckFailedException:
            key = {"pk": item["pk"], "sk": item["sk"]}
            saved = self.events.get_item(Key=key, ConsistentRead=True).get("Item")
            if saved is None:
                raise
            return saved
        return item

    def apply_status(self, item: dict[str, Any]) -> None:
        """Advance STATUS, or conditionally replace a confirmed legacy poisoned snapshot."""
        status = {**item, "sk": "STATUS"}
        status.pop("expires_at", None)
        names = {"#order": "ordering"}
        values = {":order": item["ordering"]}
        newer = "attribute_not_exists(#order) OR #order < :order"
        condition_failed = self.metadata.meta.client.exceptions.ConditionalCheckFailedException
        try:
            self.metadata.put_item(
                Item=status, ConditionExpression=newer, ExpressionAttributeNames=names,
                ExpressionAttributeValues=values,
            )
            return
        except condition_failed:
            pass

        previous = self.metadata.get_item(Key={"pk": item["pk"], "sk": "STATUS"},
                                          ConsistentRead=True).get("Item")
        if previous is None or not is_legacy_future_status(previous, self.max_future_clock_skew_seconds):
            return

        # Keep the ordinary comparison so concurrent valid samples can still advance the state.
        try:
            self.metadata.put_item(
                Item=status,
                ConditionExpression=(f"{newer} OR "
                                     "(attribute_not_exists(#guard) AND #order = :old AND #receipt = :receipt)"),
                ExpressionAttributeNames={**names, "#guard": "clock_guarded", "#receipt": "received_at_utc"},
                ExpressionAttributeValues={**values, ":old": previous["ordering"],
                                           ":receipt": previous["received_at_utc"]},
            )
        except condition_failed:
            pass

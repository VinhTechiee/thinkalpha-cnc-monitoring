"""DynamoDB and SNS adapters for the scheduled heartbeat evaluator."""

from dataclasses import asdict
import json
from typing import Any

from health_check.handler import AlertState

HEALTH_KEY = "OPERATIONAL_HEALTH"


def _key(machine_id: str, sort_key: str) -> dict[str, str]:
    return {"pk": f"MACHINE#{machine_id}", "sk": sort_key}


class DynamoHealthStore:
    def __init__(self, table: Any) -> None:
        self.table = table

    def status(self, machine_id: str) -> dict | None:
        return self.table.get_item(Key=_key(machine_id, "STATUS"), ConsistentRead=True).get("Item")

    def alert_state(self, machine_id: str) -> AlertState:
        item = self.table.get_item(Key=_key(machine_id, HEALTH_KEY), ConsistentRead=True).get("Item")
        if item is None:
            return AlertState()
        return AlertState(revision=item["revision"], alert_id=item.get("alert_id"),
                          notified=item["notified"], last_sent_ms=item.get("last_sent_ms"),
                          lease_until_ms=item["lease_until_ms"], missing_since_ms=item.get("missing_since_ms"))

    def save(self, machine_id: str, previous_revision: str | None, state: AlertState) -> bool:
        from boto3.dynamodb.conditions import Attr

        condition = Attr("pk").not_exists() if previous_revision is None else Attr("revision").eq(previous_revision)
        try:
            self.table.put_item(Item={**_key(machine_id, HEALTH_KEY), **asdict(state)},
                                ConditionExpression=condition)
        except self.table.meta.client.exceptions.ConditionalCheckFailedException:
            return False
        return True


class SnsAlerts:
    def __init__(self, client: Any, topic_arn: str) -> None:
        self.client = client
        self.topic_arn = topic_arn

    def publish(self, machine_id: str, alert_id: str, reason: str, checked_ms: int) -> None:
        self.client.publish(TopicArn=self.topic_arn, Subject="ThinkAlpha operational heartbeat alert",
                            Message=json.dumps({"alert_type": "OPERATIONAL", "machine_id": machine_id,
                                                "alert_id": alert_id, "reason": reason,
                                                "evaluated_at_epoch_ms": checked_ms}))

"""DynamoDB read adapter using only the selected keys and indexes."""

from decimal import Decimal

from boto3.dynamodb.conditions import Attr, Key

from api_index import BLOCK_INDEX, TELEMETRY_INDEX, split_order, telemetry_order


class ReadStore:
    def __init__(self, metadata, events, blocks):
        self.metadata = metadata
        self.events = events
        self.blocks = blocks

    def status(self, machine):
        return self.metadata.get_item(Key={"pk": f"MACHINE#{machine}", "sk": "STATUS"},
                                      ConsistentRead=True).get("Item")

    def telemetry(self, machine, start, end, limit, now, position=None):
        partition = f"MACHINE#{machine}"
        index_sort = Key("telemetry_order")
        # Event IDs contain ASCII lowercase letters, digits and hyphens.
        upper = telemetry_order(end, "")
        condition = index_sort.between(telemetry_order(start, ""), upper) if start is not None else index_sort.lt(upper)
        args = {"IndexName": TELEMETRY_INDEX, "KeyConditionExpression": Key("pk").eq(partition) & condition,
                "ScanIndexForward": False, "Limit": limit, "FilterExpression": Attr("expires_at").gt(now)}
        if position is not None:
            _, event_id = split_order(position)
            args["ExclusiveStartKey"] = {"pk": partition, "sk": f"EVENT#{event_id}", "telemetry_order": position}
        response = self.events.query(**args)
        return response.get("Items", []), response.get("LastEvaluatedKey", {}).get("telemetry_order")

    def complete_blocks(self, machine, experiment, limit, position=None):
        partition = f"{machine}#{experiment}"
        args = {"IndexName": BLOCK_INDEX, "KeyConditionExpression": Key("experiment_pk").eq(partition),
                "ScanIndexForward": True, "Limit": limit}
        if position is not None:
            stream, sequence = split_order(position)
            args["ExclusiveStartKey"] = {"pk": f"{partition}#{stream}", "sk": Decimal(sequence),
                                         "experiment_pk": partition, "experiment_order": position}
        response = self.blocks.query(**args)
        return response.get("Items", []), response.get("LastEvaluatedKey", {}).get("experiment_order")

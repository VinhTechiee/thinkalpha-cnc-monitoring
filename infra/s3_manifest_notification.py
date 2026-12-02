"""Build a reviewed S3 notification update from the current readback."""

import argparse
import json
from pathlib import Path
import re
from urllib.parse import unquote_plus


NOTIFICATION = "thinkalpha-dev-manifests-v1"
PREFIX = "manifests/v1/"
SUFFIX = ".json"
EVENT = "s3:ObjectCreated:*"
QUEUE = re.compile(r"arn:aws:sqs:ap-southeast-2:907813424745:thinkalpha-dev-block-events")
KINDS = ("QueueConfigurations", "TopicConfigurations", "LambdaFunctionConfigurations")


def merge(current, queue):
    if not QUEUE.fullmatch(queue):
        raise ValueError("Use the reviewed Stage A BlockQueueArn")
    desired = {"Id": NOTIFICATION, "QueueArn": queue, "Events": [EVENT],
               "Filter": {"Key": {"FilterRules": [{"Name": "prefix", "Value": PREFIX},
                                                   {"Name": "suffix", "Value": SUFFIX}]}}}
    existing = False
    for kind in KINDS:
        for entry in current.get(kind, []):
            if entry.get("Id") == NOTIFICATION:
                if kind != "QueueConfigurations" or entry != desired or existing:
                    raise ValueError("Notification ID already has a different configuration")
                existing = True
                continue
            if not any(event.startswith("s3:ObjectCreated:") for event in entry["Events"]):
                continue
            filters = {rule["Name"].lower(): unquote_plus(rule["Value"])
                       for rule in entry.get("Filter", {}).get("Key", {}).get("FilterRules", [])}
            prefix, suffix = filters.get("prefix", ""), filters.get("suffix", "")
            prefix_overlap = PREFIX.startswith(prefix) or prefix.startswith(PREFIX)
            suffix_overlap = SUFFIX.endswith(suffix) or suffix.endswith(SUFFIX)
            if prefix_overlap and suffix_overlap:
                raise ValueError("A current object-created rule overlaps the proposed manifest filter")
    if existing:
        return current
    return {**current, "QueueConfigurations": [*current.get("QueueConfigurations", []), desired]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--current", type=Path, required=True)
    parser.add_argument("--queue-arn", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    text = args.current.read_text(encoding="utf-8-sig").strip()
    # The AWS CLI prints nothing when the bucket has no notification configuration.
    current = json.loads(text) if text else {}
    proposed = merge(current, args.queue_arn)
    with args.output.open("x", encoding="utf-8") as output:
        json.dump(proposed, output, indent=2)


if __name__ == "__main__":
    main()

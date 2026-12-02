"""Stable sort keys for the sparse HTTP API indexes."""

from validation_v1 import valid_id


TELEMETRY_INDEX = "TelemetryByTime"
BLOCK_INDEX = "BlocksByExperiment"
NANOSECOND_OFFSET = 10**21


def telemetry_order(timestamp_ns: int, event_id: str) -> str:
    return f"{timestamp_ns + NANOSECOND_OFFSET:022d}#{event_id}"


def block_index_fields(manifest: dict) -> dict:
    machine, experiment, stream = (manifest[field] for field in ("machine_id", "experiment_id", "stream_id"))
    return {"experiment_pk": f"{machine}#{experiment}",
            "experiment_order": f"{stream}#{int(manifest['block_seq']):016d}"}


def split_order(value: str) -> tuple[str, str]:
    head, separator, tail = value.partition("#")
    if not separator or not valid_id(tail):
        raise ValueError("Invalid index position")
    return head, tail

"""Project validated records onto the public API fields and units."""

from datetime import timedelta
from decimal import Decimal

from health_check.handler import heartbeat_issue
from validation_v1 import EPOCH, timestamp_ns


NS = 1_000_000_000
FEATURE_UNITS = {"baseline-v1": {"Fx_rms": "N"}, "tpf-v1": {"TPF": "Hz"}}


def utc(value):
    seconds, fraction = divmod(timestamp_ns(value), NS)
    whole = (EPOCH + timedelta(seconds=seconds)).isoformat(timespec="seconds").removesuffix("+00:00")
    return f"{whole}.{fraction:09d}Z"


def measurement(value, unit):
    number = Decimal(str(value))
    if not number.is_finite():
        raise ValueError("Invalid stored measurement")
    return {"value": str(number), "unit": unit}


def age_seconds(instant, now):
    return max(0, (now - instant) // NS)


def status(machine, item, now, stale_seconds):
    issue = heartbeat_issue(item, now // 1_000_000, stale_seconds * 1000)
    if issue in {"HEARTBEAT_MISSING", "HEARTBEAT_INVALID"}:
        return {"machine_id": machine, "state": "unknown", "heartbeat": None, "quality_flags": [issue]}
    p = item["payload"]
    event_time = p["event_time_utc"]
    received = timestamp_ns(item["received_at_utc"])
    effective = min(received, timestamp_ns(event_time)) if event_time is not None else received
    return {"machine_id": machine, "state": "stale" if issue == "HEARTBEAT_STALE" else p["state"],
            "heartbeat": {"wire_schema_version": int(p["schema_version"]), "event_id": p["event_id"],
                          "event_time_utc": utc(event_time) if event_time is not None else None,
                          "received_at_utc": utc(item["received_at_utc"]), "age_seconds": age_seconds(effective, now),
                          "backlog_blocks": int(p["backlog_blocks"]), "disk_free_bytes": int(p["disk_free_bytes"]),
                          "agent_version": p["agent_version"]}, "quality_flags": [issue] if issue else []}


def telemetry(item, now):
    p = item["payload"]
    units = FEATURE_UNITS.get(p["feature_config_id"], {})
    features = {name: measurement(value, units.get(name)) for name, value in p["features"].items()}
    flags = list(p["quality_flags"])
    if any(feature["unit"] is None for feature in features.values()) and "UNIT_UNREGISTERED" not in flags:
        flags.append("UNIT_UNREGISTERED")
    return {"wire_schema_version": int(p["schema_version"]), "machine_id": p["machine_id"],
            "event_id": p["event_id"], "event_time_utc": utc(p["event_time_utc"]),
            "received_at_utc": utc(item["received_at_utc"]),
            "age_seconds": age_seconds(timestamp_ns(p["event_time_utc"]), now),
            "experiment_id": p["experiment_id"], "stream_id": p["stream_id"], "block_seq": int(p["block_seq"]),
            "window_start_utc": utc(p["window_start_utc"]), "window_end_utc": utc(p["window_end_utc"]),
            "feature_config_id": p["feature_config_id"], "features": features, "quality_flags": flags}


def block(item):
    p = item["manifest"]
    fields = ("machine_id", "experiment_id", "stream_id", "tool_id", "daq_config_id", "feature_config_id",
              "raw_sha256", "channel_units")
    integers = ("block_seq", "first_sample_seq", "last_sample_seq", "sample_count", "raw_bytes")
    measures = {"nominal_sample_rate_hz": "Hz", "spindle_speed": "rpm", "feed_rate": "mm/min",
                "depth_of_cut": "mm", "width_of_cut": "mm"}
    return {**{name: p[name] for name in fields}, **{name: int(p[name]) for name in integers},
            **{name: measurement(p[name], unit) for name, unit in measures.items()},
            "wire_schema_version": int(p["schema_version"]), "state": "COMPLETE",
            "start_utc": utc(p["start_utc"]), "end_utc": utc(p["end_utc"])}

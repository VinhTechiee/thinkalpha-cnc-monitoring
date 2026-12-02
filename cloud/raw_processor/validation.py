"""Xác thực manifest và mẫu CSV theo hợp đồng v1."""

from dataclasses import dataclass
from decimal import Decimal
from hashlib import sha256
from io import BytesIO, TextIOWrapper
import math
import re
from typing import Any

from validation_v1 import InvalidData, check, dynamo_number, finite_number, timestamp_ns, uint, valid_id

MAX_RAW = 32 * 1024 * 1024
MAX_MANIFEST = 16 * 1024
UNITS = {"Fx": "N", "Fy": "N", "Fz": "N", "ax": "m/s^2", "ay": "m/s^2",
         "az": "m/s^2", "acoustic": "V", "temperature": "degC"}
SAMPLE = re.compile(r"-?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?")


@dataclass(frozen=True)
class SamplingConfig:
    """Thứ tự kênh, chu kỳ danh định và dung sai timestamp."""

    channels: tuple[str, ...]
    period_ns: int
    tolerance_ns: int


def manifest_for_storage(value: Any) -> Any:
    """Validate numeric leaves, including optional extension fields, before claiming the block."""
    if type(value) in (int, float, Decimal):
        return dynamo_number(value, "MANIFEST_NUMBER_RANGE")
    if isinstance(value, dict):
        return {key: manifest_for_storage(item) for key, item in value.items()}
    if isinstance(value, list):
        return [manifest_for_storage(item) for item in value]
    return value


def validate_manifest(manifest: Any, key: str, configs: dict[str, Any]) -> SamplingConfig:
    """Kiểm tra manifest, đối chiếu namespace và tra cấu hình DAQ."""
    check(isinstance(manifest, dict) and type(manifest.get("schema_version")) is int
          and manifest["schema_version"] == 1, "MANIFEST_VERSION")
    for field in ("machine_id", "experiment_id", "stream_id", "tool_id",
                  "daq_config_id", "feature_config_id"):
        check(valid_id(manifest.get(field)), field)
    for field in ("block_seq", "first_sample_seq", "last_sample_seq", "sample_count", "raw_bytes"):
        check(uint(manifest.get(field)), field)
    for field in ("spindle_speed", "feed_rate", "depth_of_cut", "width_of_cut"):
        check(finite_number(manifest.get(field)) and manifest[field] >= 0, field)
    rate = manifest.get("nominal_sample_rate_hz")
    check(finite_number(rate) and rate > 0, "SAMPLE_RATE")
    check(manifest["sample_count"] > 0
          and manifest["last_sample_seq"] - manifest["first_sample_seq"] == manifest["sample_count"] - 1
          and (manifest["block_seq"] != 0 or manifest["first_sample_seq"] == 0), "SEQUENCE_RANGE")
    digest = manifest.get("raw_sha256")
    check(0 < manifest["raw_bytes"] <= MAX_RAW and isinstance(digest, str)
          and re.fullmatch(r"[0-9a-f]{64}", digest), "RAW_DESCRIPTOR")
    start = timestamp_ns(manifest.get("start_utc"), exact=True)
    end = timestamp_ns(manifest.get("end_utc"), exact=True)
    check(start == end if manifest["sample_count"] == 1 else start < end, "BLOCK_TIME_RANGE")
    path = "/".join(str(manifest[field]) for field in ("machine_id", "experiment_id", "stream_id", "block_seq"))
    check(key == f"manifests/v1/{path}.json" and manifest.get("raw_key") == f"raw/v1/{path}.csv", "OBJECT_KEY")
    channel_units = manifest.get("channel_units")
    check(isinstance(channel_units, dict), "CHANNEL_UNITS")
    channels = tuple(channel for channel in UNITS if channel in channel_units)
    check(channels and len(channels) == len(channel_units), "CHANNELS")
    config = configs.get(manifest["daq_config_id"])
    check(isinstance(config, dict) and uint(config.get("tolerance_ns"))
          and finite_number(config.get("sample_rate_hz"))
          and Decimal(str(config["sample_rate_hz"])) == Decimal(str(rate))
          and config.get("channels") == list(channels), "DAQ_CONFIG")
    for channel in channels:
        unit = config.get("acoustic_unit") if channel == "acoustic" else UNITS[channel]
        check((channel != "acoustic" or unit in ("V", "Pa")) and channel_units[channel] == unit,
              "CHANNEL_UNITS")
    # Cùng quy tắc làm tròn với Math.round của phiên bản Node.js.
    period = 1e9 / float(rate) if float(rate) else math.inf
    check(math.isfinite(period) and 0.5 <= period <= 2**53 - 1, "SAMPLE_PERIOD")
    return SamplingConfig(channels, math.floor(period + 0.5), config["tolerance_ns"])


def validate_csv(raw: bytes, manifest: dict[str, Any], sampling: SamplingConfig) -> None:
    """Kiểm tra đúng byte gốc, sau đó đọc CSV theo từng dòng."""
    check(len(raw) == manifest["raw_bytes"], "RAW_SIZE")
    check(sha256(raw).hexdigest() == manifest["raw_sha256"], "RAW_CHECKSUM")
    try:
        # newline="\n" chỉ tách LF, chấp nhận CRLF và giữ nguyên thứ tự mẫu.
        with TextIOWrapper(BytesIO(raw), encoding="utf-8", newline="\n") as stream:
            header = stream.readline().removesuffix("\n").removesuffix("\r")
            check(header == ",".join(("sample_seq", "timestamp_utc", *sampling.channels)), "CSV_HEADER")
            previous = None
            last_timestamp = None
            count = 0
            for count, line in enumerate(stream, start=1):
                check(count <= manifest["sample_count"], "RECORD_COUNT")
                columns = line.removesuffix("\n").removesuffix("\r").split(",")
                check(len(columns) == len(sampling.channels) + 2, "CSV_VALUES")
                sequence, timestamp, *values = columns
                check(sequence == str(manifest["first_sample_seq"] + count - 1), "SAMPLE_SEQUENCE")
                current = timestamp_ns(timestamp, exact=True)
                if previous is None:
                    check(timestamp == manifest["start_utc"], "CSV_START")
                else:
                    check(current > previous and abs(current - previous - sampling.period_ns)
                          <= sampling.tolerance_ns, "CSV_TIMING")
                check(all(SAMPLE.fullmatch(value) and math.isfinite(float(value)) for value in values),
                      "CSV_VALUES")
                previous, last_timestamp = current, timestamp
            check(count == manifest["sample_count"], "RECORD_COUNT")
            check(last_timestamp == manifest["end_utc"], "CSV_END")
    except UnicodeDecodeError:
        raise InvalidData("CSV_ENCODING") from None

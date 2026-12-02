"""Acquire synthetic-v1 samples or replay closed v1 CSV files into the local spool."""

import argparse
from collections.abc import Iterable, Iterator
from contextlib import closing
from dataclasses import dataclass
from datetime import timedelta
from hashlib import sha256
from io import BytesIO
from itertools import chain
import json
import re
import sqlite3
from pathlib import Path
from time import time_ns
from typing import BinaryIO

from cloud.validation_v1 import EPOCH, check, dynamo_number, finite_number, timestamp_ns, uint, valid_id
from edge.experiment_metadata import v1_machining_fields
from edge.spool import Position, Spool


EXAMPLES = Path(__file__).parent / "config" / "examples"
MAX_RAW_BYTES = 32 * 1024 * 1024  # v1 cloud ingest limit
NANOSECONDS = 1_000_000_000
SAMPLE_NUMBER = re.compile(rb"-?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?")
SAMPLE_SEQUENCE = re.compile(rb"0|[1-9][0-9]{0,15}")


def _read_json(path: Path) -> dict:
    document = json.loads(path.read_text(encoding="utf-8"))
    check(isinstance(document, dict), "CONFIG_OBJECT")
    return document


def _format_timestamp(value: int) -> str:
    seconds, fraction = divmod(value, NANOSECONDS)
    date = (EPOCH + timedelta(seconds=seconds)).isoformat(timespec="seconds").removesuffix("+00:00")
    return f"{date}.{fraction:09d}Z"


@dataclass(frozen=True)
class Sample:
    sequence: int
    timestamp: str
    timestamp_ns: int
    line: bytes


class Capture:
    """Build v1 blocks for the enabled synthetic-v1 profile and one experiment."""

    def __init__(self, spool: Spool, experiment: dict, *, block_samples: int | None = None,
                 max_raw_bytes: int | None = None) -> None:
        check(type(experiment.get("SchemaVersion")) is int and experiment["SchemaVersion"] == 1,
              "EXPERIMENT_VERSION")
        self.fields = v1_machining_fields(experiment)
        check(all(valid_id(self.fields[key]) for key in ("experiment_id", "tool_id")), "EXPERIMENT_IDS")
        for field in ("spindle_speed", "feed_rate", "depth_of_cut", "width_of_cut"):
            value = self.fields[field]
            check(finite_number(value) and value >= 0, field)
            dynamo_number(value, field)

        profiles = _read_json(EXAMPLES / "daq-profiles.v1.json")["Profiles"]
        profile = next((p for p in profiles if p["DaqConfigId"] == "synthetic-v1"), None)
        check(profile is not None, "SYNTHETIC_PROFILE")
        self.rate = profile["SampleRateHz"]
        check(profile["Enabled"] and self.rate == 1000 and profile["TimestampToleranceNs"] == 0,
              "SYNTHETIC_PROFILE")
        self.period = NANOSECONDS // self.rate
        self.stream = (profile["MachineId"], self.fields["experiment_id"], profile["StreamId"])
        self.units = {channel: profile["Unit"][channel] for channel in profile["Channels"]}
        self.header = (",".join(("sample_seq", "timestamp_utc", *self.units)) + "\n").encode("ascii")
        gateway = _read_json(EXAMPLES / "edge-gateway.v1.json")
        self.block_samples = gateway["RawBlockDurationSeconds"] * self.rate if block_samples is None else block_samples
        self.max_raw_bytes = gateway["RawMaxBlockSizeMiB"] * 1024**2 if max_raw_bytes is None else max_raw_bytes
        check(uint(self.block_samples) and self.block_samples > 0, "BLOCK_SAMPLE_LIMIT")
        check(uint(self.max_raw_bytes) and len(self.header) < self.max_raw_bytes <= MAX_RAW_BYTES, "BLOCK_BYTE_LIMIT")
        self.spool = spool

    def synthetic(self, count: int, start: str | None = None) -> int:
        """Generate a finite sequence at a logical 1 ms interval, resuming after the last block."""
        check(uint(count) and count > 0, "SAMPLE_COUNT")
        position = self.spool.position(self.stream)
        check(uint(position.sample_seq + count - 1), "SAMPLE_SEQUENCE")
        start_ns = timestamp_ns(start, exact=True) if start is not None else time_ns()
        if position.last_timestamp_ns is not None:
            next_ns = position.last_timestamp_ns + self.period
            check(start is None or start_ns == next_ns, "CSV_TIMING")
            start_ns = next_ns
        _format_timestamp(start_ns + (count - 1) * self.period)  # Validate the full requested UTC range.
        samples = self._synthetic_samples(position.sample_seq, count, start_ns)
        return self._capture(position, samples, self.header)

    def _synthetic_samples(self, first: int, count: int, start_ns: int) -> Iterator[Sample]:
        for offset in range(count):
            sequence = first + offset
            sample_ns = start_ns + offset * self.period
            timestamp = _format_timestamp(sample_ns)
            values = (f"{((sequence + channel) % 101 - 50) / 100:.2f}" for channel in range(len(self.units)))
            line = ",".join((str(sequence), timestamp, *values)) + "\n"
            yield Sample(sequence, timestamp, sample_ns, line.encode("ascii"))

    def replay(self, path: Path) -> int:
        """Append a closed CSV, skipping a matching committed prefix when replay starts at zero."""
        position = self.spool.position(self.stream)
        with path.open("rb") as source:
            header = source.readline(len(self.header) + 1)
            check(header.removesuffix(b"\n").removesuffix(b"\r") == self.header[:-1], "CSV_HEADER")
            samples = self._csv_samples(source)
            first = next(samples, None)
            check(first is not None, "CSV_EMPTY")
            samples = chain((first,), samples)
            if first.sequence == 0 and position.sample_seq:
                with closing(self.spool.blocks(self.stream, before=position.block_seq)) as blocks:
                    for raw, _ in blocks:
                        rows = BytesIO(raw)
                        rows.readline()
                        for row in rows:
                            sample = next(samples, None)
                            if sample is None:
                                return 0
                            check(sample.line.rstrip(b"\r\n") == row.rstrip(b"\r\n"), "CSV_REPLAY_CONFLICT")
            return self._capture(position, samples, header)

    def _csv_samples(self, source: BinaryIO) -> Iterator[Sample]:
        while line := source.readline(MAX_RAW_BYTES + 1):
            check(len(line) <= MAX_RAW_BYTES, "CSV_ROW_SIZE")
            row = line.removesuffix(b"\n").removesuffix(b"\r")
            columns = row.split(b",", len(self.units) + 2)
            check(len(columns) == len(self.units) + 2, "CSV_VALUES")
            sequence, encoded_timestamp, *values = columns
            check(SAMPLE_SEQUENCE.fullmatch(sequence) and uint(int(sequence)), "SAMPLE_SEQUENCE")
            check(all(SAMPLE_NUMBER.fullmatch(value) and finite_number(float(value)) for value in values), "CSV_VALUES")
            timestamp = encoded_timestamp.decode("ascii")
            yield Sample(int(sequence), timestamp, timestamp_ns(timestamp, exact=True), line)

    def _capture(self, position: Position, samples: Iterable[Sample], header: bytes) -> int:
        first_block = position.block_seq
        expected_sequence, last_ns = position.sample_seq, position.last_timestamp_ns
        rows: list[Sample] = []
        size = len(header)
        for sample in samples:
            check(sample.sequence == expected_sequence, "SAMPLE_SEQUENCE")
            check(last_ns is None or sample.timestamp_ns - last_ns == self.period, "CSV_TIMING")
            check(len(header) + len(sample.line) <= self.max_raw_bytes, "CSV_ROW_SIZE")
            if size + len(sample.line) > self.max_raw_bytes:
                position = self._commit(position, rows, header)
                rows, size = [], len(header)
            rows.append(sample)
            size += len(sample.line)
            expected_sequence, last_ns = sample.sequence + 1, sample.timestamp_ns
            if len(rows) == self.block_samples or size == self.max_raw_bytes:
                position = self._commit(position, rows, header)
                rows, size = [], len(header)
        if rows:
            position = self._commit(position, rows, header)
        return position.block_seq - first_block

    def _commit(self, position: Position, rows: list[Sample], header: bytes) -> Position:
        check(uint(position.block_seq), "BLOCK_SEQUENCE")
        first, last = rows[0], rows[-1]
        raw = b"".join(chain((header,), (sample.line for sample in rows)))
        machine, experiment, stream = self.stream
        block_path = f"{machine}/{experiment}/{stream}/{position.block_seq}"
        manifest = {
            **self.fields, "schema_version": 1, "machine_id": machine, "stream_id": stream,
            "block_seq": position.block_seq, "start_utc": first.timestamp, "end_utc": last.timestamp,
            "first_sample_seq": first.sequence, "last_sample_seq": last.sequence, "sample_count": len(rows),
            "nominal_sample_rate_hz": self.rate, "raw_key": f"raw/v1/{block_path}.csv",
            "raw_bytes": len(raw), "raw_sha256": sha256(raw).hexdigest(), "channel_units": self.units,
            "daq_config_id": "synthetic-v1", "feature_config_id": "baseline-v1",
        }
        document = json.dumps(manifest, allow_nan=False, separators=(",", ":")).encode("utf-8")
        self.spool.append(self.stream, position, last.sequence, last.timestamp_ns, raw, document)
        return Position(position.block_seq + 1, last.sequence + 1, last.timestamp_ns)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--spool", type=Path, default=Path("spool/thinkalpha.sqlite3"))
    parser.add_argument("--experiment", type=Path, default=EXAMPLES / "experiment.v1.json")
    commands = parser.add_subparsers(dest="source", required=True)
    synthetic = commands.add_parser("synthetic", help="generate a finite synthetic-v1 run")
    synthetic.add_argument("--samples", type=int, required=True)
    synthetic.add_argument("--start-utc", help="optional UTC timestamp with nine fractional digits")
    replay = commands.add_parser("replay", help="replay a closed synthetic-v1 CSV")
    replay.add_argument("csv", type=Path)
    args = parser.parse_args()
    try:
        experiment = _read_json(args.experiment)
        with Spool(args.spool) as spool:
            capture = Capture(spool, experiment)
            count = (capture.synthetic(args.samples, args.start_utc) if args.source == "synthetic"
                     else capture.replay(args.csv))
    except (OSError, ValueError, KeyError, OverflowError, sqlite3.Error) as error:
        parser.exit(1, f"Acquisition stopped: {error}\n")
    print(f"Committed {count} block(s).")


if __name__ == "__main__":
    main()

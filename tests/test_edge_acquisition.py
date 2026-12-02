"""Exercise B4.1 through the spool and the existing cloud v1 validators."""

from contextlib import closing
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest

from raw_processor.validation import validate_csv, validate_manifest

from edge.acquisition import Capture, EXAMPLES
from edge.spool import Position, Spool


FIXTURES = Path(__file__).parent / "fixtures"
START = "2026-11-09T01:00:00.000000000Z"
CONFIGS = {"synthetic-v1": {
    "sample_rate_hz": 1000, "tolerance_ns": 0, "acoustic_unit": "V",
    "channels": ["Fx", "Fy", "Fz", "ax", "ay", "az", "acoustic", "temperature"],
}}


class AcquisitionTests(unittest.TestCase):
    def setUp(self):
        self.directory = self.enterContext(TemporaryDirectory())
        self.db_path = Path(self.directory) / "spool" / "thinkalpha.sqlite3"
        self.source = Path(self.directory) / "source.csv"
        self.fixture = (FIXTURES / "block.csv").read_bytes()
        self.experiment = json.loads((EXAMPLES / "experiment.v1.json").read_text(encoding="utf-8"))

    def manifests(self, capture):
        result = []
        for raw, document in capture.spool.blocks(capture.stream):
            manifest = json.loads(document)
            key = manifest["raw_key"].replace("raw/v1/", "manifests/v1/", 1).removesuffix(".csv") + ".json"
            validate_csv(raw, manifest, validate_manifest(manifest, key, CONFIGS))
            result.append(manifest)
        return result

    def test_synthetic_uses_configured_block_duration_and_inclusive_bounds(self):
        with Spool(self.db_path) as spool:
            capture = Capture(spool, self.experiment)
            self.assertEqual(capture.synthetic(10_001, START), 2)
            first, last = self.manifests(capture)
            self.assertEqual((first["sample_count"], last["sample_count"]), (10_000, 1))
            self.assertEqual(first["start_utc"], START)
            self.assertEqual(first["end_utc"], "2026-11-09T01:00:09.999000000Z")
            self.assertEqual(last["start_utc"], last["end_utc"])
            self.assertEqual((last["block_seq"], last["first_sample_seq"]), (1, 10_000))

    def test_synthetic_resumes_sequence_and_nanosecond_clock_after_reopen(self):
        with Spool(self.db_path) as spool:
            Capture(spool, self.experiment).synthetic(1, "2026-11-09T01:00:00.999999999Z")
        with Spool(self.db_path) as spool:
            capture = Capture(spool, self.experiment)
            with self.assertRaisesRegex(ValueError, "CSV_TIMING"):
                capture.synthetic(1, START)
            self.assertEqual(capture.synthetic(2), 1)
            first, last = self.manifests(capture)
            self.assertEqual((first["block_seq"], last["block_seq"]), (0, 1))
            self.assertEqual(last["start_utc"], "2026-11-09T01:00:01.000999999Z")
            self.assertEqual((last["first_sample_seq"], last["last_sample_seq"]), (1, 2))

    def test_fixture_replay_preserves_raw_and_manifest_values_and_is_idempotent(self):
        with Spool(self.db_path) as spool:
            capture = Capture(spool, self.experiment)
            self.assertEqual(capture.replay(FIXTURES / "block.csv"), 1)
            original = list(spool.blocks(capture.stream))
            self.assertEqual(original[0][0], self.fixture)
            expected = json.loads((FIXTURES / "manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(self.manifests(capture), [expected])
        with Spool(self.db_path) as spool:
            capture = Capture(spool, self.experiment)
            self.assertEqual(capture.replay(FIXTURES / "block.csv"), 0)
            self.assertEqual(list(spool.blocks(capture.stream)), original)

    def test_replay_appends_uncommitted_tail_from_full_file_or_contiguous_segment(self):
        header, first, second = self.fixture.splitlines(keepends=True)
        third = second.replace(b"1,2026", b"2,2026", 1).replace(b".001000000Z", b".002000000Z")
        self.source.write_bytes(header + first)
        with Spool(self.db_path) as spool:
            self.assertEqual(Capture(spool, self.experiment).replay(self.source), 1)
        with Spool(self.db_path) as spool:
            capture = Capture(spool, self.experiment)
            self.assertEqual(capture.replay(FIXTURES / "block.csv"), 1)
            self.source.write_bytes(header + third)
            self.assertEqual(capture.replay(self.source), 1)
            self.assertEqual([m["first_sample_seq"] for m in self.manifests(capture)], [0, 1, 2])

    def test_replay_rejects_conflicting_committed_values(self):
        with Spool(self.db_path) as spool:
            capture = Capture(spool, self.experiment)
            capture.replay(FIXTURES / "block.csv")
            self.source.write_bytes(self.fixture.replace(b"12.5", b"12.6"))
            with self.assertRaisesRegex(ValueError, "CSV_REPLAY_CONFLICT"):
                capture.replay(self.source)
            self.assertEqual(spool.position(capture.stream).block_seq, 1)

    def test_replay_accepts_crlf_and_missing_final_newline(self):
        raw = self.fixture.rstrip(b"\n").replace(b"\n", b"\r\n")
        self.source.write_bytes(raw)
        with Spool(self.db_path) as spool:
            capture = Capture(spool, self.experiment)
            capture.replay(self.source)
            self.assertEqual(list(spool.blocks(capture.stream))[0][0], raw)
            self.assertEqual(len(self.manifests(capture)), 1)
            self.assertEqual(capture.replay(FIXTURES / "block.csv"), 0)

    def test_replay_checks_header_time_sequence_and_numeric_format(self):
        invalid = (
            (b"sample_seq", b"\xef\xbb\xbfsample_seq", "CSV_HEADER"),
            (b"1,2026", b"2,2026", "SAMPLE_SEQUENCE"),
            (b".001000000Z", b".002000000Z", "CSV_TIMING"),
            (b".001000000Z", b".001Z", "TIMESTAMP"),
            (b"12.5", b"1e9999", "CSV_VALUES"),
        )
        with Spool(self.db_path) as spool:
            capture = Capture(spool, self.experiment)
            for old, new, error in invalid:
                with self.subTest(error=error):
                    self.source.write_bytes(self.fixture.replace(old, new, 1))
                    with self.assertRaisesRegex(ValueError, error):
                        capture.replay(self.source)
                    self.assertEqual(spool.position(capture.stream), Position())

    def test_byte_boundary_splits_blocks_and_rejects_an_oversize_row(self):
        header, first, _ = self.fixture.splitlines(keepends=True)
        with Spool(self.db_path) as spool:
            capture = Capture(spool, self.experiment, max_raw_bytes=len(header + first) - 1)
            with self.assertRaisesRegex(ValueError, "CSV_ROW_SIZE"):
                capture.replay(FIXTURES / "block.csv")
            self.assertEqual(spool.position(capture.stream), Position())
            capture = Capture(spool, self.experiment, max_raw_bytes=len(header + first) + 1)
            self.assertEqual(capture.replay(FIXTURES / "block.csv"), 2)
            self.assertEqual([m["sample_count"] for m in self.manifests(capture)], [1, 1])

    def test_failure_leaves_committed_prefix_and_allows_corrected_replay(self):
        recovery = self.fixture.replace(b"1,2026", b"2,2026", 1)
        self.source.write_bytes(recovery)
        with Spool(self.db_path) as spool:
            capture = Capture(spool, self.experiment, block_samples=1)
            with self.assertRaisesRegex(ValueError, "SAMPLE_SEQUENCE"):
                capture.replay(self.source)
            self.assertEqual(len(self.manifests(capture)), 1)
        with Spool(self.db_path) as spool:
            capture = Capture(spool, self.experiment, block_samples=1)
            self.assertEqual(capture.replay(FIXTURES / "block.csv"), 1)
            self.assertEqual(len(self.manifests(capture)), 2)

    def test_stale_writer_cannot_overwrite_a_committed_pair(self):
        with Spool(self.db_path) as first, Spool(self.db_path) as second:
            capture = Capture(first, self.experiment)
            stale = second.position(capture.stream)
            capture.replay(FIXTURES / "block.csv")
            with self.assertRaisesRegex(ValueError, "Spool advanced"):
                second.append(capture.stream, stale, 1, 0, b"changed", b"{}")
            self.assertEqual(list(first.blocks(capture.stream))[0][0], self.fixture)

    def test_failed_database_write_does_not_advance_position(self):
        with Spool(self.db_path) as spool:
            capture = Capture(spool, self.experiment)
            with closing(sqlite3.connect(self.db_path)) as db:
                db.execute("""CREATE TRIGGER fail_write BEFORE INSERT ON blocks
                              BEGIN SELECT RAISE(ABORT, 'injected failure'); END""")
            with self.assertRaisesRegex(sqlite3.IntegrityError, "injected failure"):
                capture.replay(FIXTURES / "block.csv")
            self.assertEqual(spool.position(capture.stream), Position())
            self.assertEqual(list(spool.blocks(capture.stream)), [])

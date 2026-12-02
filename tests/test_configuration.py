"""Check the offline edge schemas and their v1 experiment compatibility."""

from pathlib import Path
import json
import unittest

from edge.experiment_metadata import tooth_passing_frequency_hz, v1_machining_fields

try:
    from jsonschema import Draft202012Validator
except ModuleNotFoundError:
    Draft202012Validator = None


TEST_DIR = Path(__file__).resolve().parent
CONFIG = TEST_DIR.parent / "edge" / "config"


def load_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


@unittest.skipIf(Draft202012Validator is None, "Install edge/config/requirements-test.txt for schema checks.")
class ConfigurationSchemaTests(unittest.TestCase):
    def validator(self, name: str):
        schema = load_json(CONFIG / "schemas" / f"{name}.v1.schema.json")
        Draft202012Validator.check_schema(schema)
        return Draft202012Validator(schema)

    def test_v1_examples_validate(self) -> None:
        for schema, example in (
            ("daq-profile", "daq-profiles"),
            ("experiment", "experiment"),
            ("edge-gateway", "edge-gateway"),
            ("feature-config", "feature-config"),
        ):
            with self.subTest(example=example):
                self.validator(schema).validate(load_json(CONFIG / "examples" / f"{example}.v1.json"))

    def test_force_candidates_are_inactive_until_characterized(self) -> None:
        profiles = load_json(CONFIG / "examples" / "daq-profiles.v1.json")["Profiles"]
        force = [profile for profile in profiles if profile["StreamKind"] == "force"]
        self.assertEqual([profile["SampleRateHz"] for profile in force], [500, 1000, 12000])
        validator = self.validator("daq-profile")
        for profile in force:
            with self.subTest(rate=profile["SampleRateHz"]):
                self.assertEqual(profile["Channels"], ["Fx", "Fy", "Fz"])
                self.assertFalse(profile["Enabled"])
                self.assertIsNone(profile["CalibrationMatrix"])
                self.assertIsNone(profile["SensorRange"])
                self.assertIsNone(profile["TimestampToleranceNs"])
                self.assertFalse(validator.is_valid({
                    "SchemaVersion": 1,
                    "Profiles": [{**profile, "Enabled": True}],
                }))

    def test_active_acoustic_pascal_requires_calibration(self) -> None:
        profiles = load_json(CONFIG / "examples" / "daq-profiles.v1.json")["Profiles"]
        acoustic = next(profile for profile in profiles if profile["StreamKind"] == "acoustic")
        selected = {
            **acoustic, "Enabled": True, "SampleRateHz": 100, "TimestampToleranceNs": 1,
            "Unit": {"acoustic": "Pa"},
        }
        validator = self.validator("daq-profile")
        self.assertFalse(validator.is_valid({"SchemaVersion": 1, "Profiles": [selected]}))
        selected.update(CalibrationStatus="verified", CalibrationId="example-calibration")
        self.assertTrue(validator.is_valid({"SchemaVersion": 1, "Profiles": [selected]}))

    def test_gateway_replay_requires_local_buffer(self) -> None:
        gateway = load_json(CONFIG / "examples" / "edge-gateway.v1.json")
        validator = self.validator("edge-gateway")
        self.assertFalse(validator.is_valid({**gateway, "EnableLocalBuffer": False}))
        self.assertFalse(validator.is_valid({**gateway, "MachineId": "CNC_01"}))

    def test_feature_overlap_leaves_progress_between_windows(self) -> None:
        features = load_json(CONFIG / "examples" / "feature-config.v1.json")
        self.assertFalse(self.validator("feature-config").is_valid({**features, "FeatureOverlapPercent": 100}))


class ExperimentMetadataTests(unittest.TestCase):
    def test_synthetic_profile_matches_existing_manifest(self) -> None:
        fixture = load_json(TEST_DIR / "fixtures" / "manifest.json")
        profiles = load_json(CONFIG / "examples" / "daq-profiles.v1.json")["Profiles"]
        self.assertEqual([profile["DaqConfigId"] for profile in profiles if profile["Enabled"]], ["synthetic-v1"])
        synthetic = next(profile for profile in profiles if profile["DaqConfigId"] == fixture["daq_config_id"])
        self.assertEqual(synthetic["MachineId"], fixture["machine_id"])
        self.assertEqual(synthetic["StreamId"], fixture["stream_id"])
        self.assertEqual(synthetic["SampleRateHz"], fixture["nominal_sample_rate_hz"])
        self.assertEqual(synthetic["Channels"], list(fixture["channel_units"]))
        self.assertEqual(synthetic["Unit"], fixture["channel_units"])
        self.assertEqual(synthetic["TimestampToleranceNs"], 0)

    def test_experiment_projection_matches_existing_manifest(self) -> None:
        experiment = load_json(CONFIG / "examples" / "experiment.v1.json")
        fixture = load_json(TEST_DIR / "fixtures" / "manifest.json")
        fields = ("experiment_id", "tool_id", "spindle_speed", "feed_rate", "depth_of_cut", "width_of_cut")
        self.assertEqual(v1_machining_fields(experiment), {field: fixture[field] for field in fields})
        self.assertNotIn("ToolWearVBMm", experiment)
        with self.assertRaises(ValueError):
            v1_machining_fields({**experiment, "FeedRateMmMin": None})

    def test_tpf_handles_active_stopped_and_unknown_spindles(self) -> None:
        self.assertEqual(tooth_passing_frequency_hz(6000, 4), 400)
        self.assertAlmostEqual(tooth_passing_frequency_hz(1750, 5), 145.83333333333334)
        self.assertEqual(tooth_passing_frequency_hz(0, 4), 0)
        self.assertIsNone(tooth_passing_frequency_hz(6000, None))
        self.assertIsNone(tooth_passing_frequency_hz(None, 4))

    def test_tpf_rejects_invalid_values(self) -> None:
        for speed, teeth in ((-1, 4), (True, 4), (1, True), (1, 0), (float("nan"), 4), (1e308, 600)):
            with self.subTest(speed=speed, teeth=teeth), self.assertRaises(ValueError):
                tooth_passing_frequency_hz(speed, teeth)

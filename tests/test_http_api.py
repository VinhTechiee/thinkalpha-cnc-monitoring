"""HTTP API contract, DynamoDB query and writer regressions."""

import json
from decimal import Decimal
from pathlib import Path
import unittest
from unittest.mock import Mock, patch

from botocore.exceptions import ClientError
from jsonschema import Draft202012Validator, FormatChecker

from api.cursor import Cursors
from api.handler import Api, BLOCKS, HEALTH, HISTORY, LATEST, ROOT, STATUS, lambda_handler
from api.store import ReadStore
from api_index import block_index_fields, telemetry_order
from raw_processor.aws import BlockTable
from telemetry_processor.handler import normalize
from validation_v1 import timestamp_ns


PROJECT = "123456789012"
PRINCIPAL = "AROAEXAMPLEPRINCIPAL1"
NOW = timestamp_ns("2026-12-01T00:05:00Z")
RANGE = "from=2026-12-01T00:00:00Z&to=2026-12-01T00:05:00Z"
SPEC = json.loads(Path("contracts/http/v1/openapi.json").read_text(encoding="utf-8"))


def v2(route, query="", *, machine="cnc-01", experiment="synthetic-example", key="fake-session-1"):
    return {"version": "2.0", "routeKey": route, "rawQueryString": query,
            "pathParameters": {"machine_id": machine, "experiment_id": experiment},
            "requestContext": {"requestId": "abcde=", "http": {"method": "GET"},
                               "authorizer": {"iam": {"accountId": PROJECT, "userId": PRINCIPAL + ":session",
                                                     "userArn": f"arn:aws:sts::{PROJECT}:assumed-role/reader/session",
                                                     "accessKey": key}}},
            "headers": {"origin": "https://unapproved.example", "authorization": "never-output"}}


def schema_for(route, status):
    def convert(node):
        if isinstance(node, list):
            return [convert(child) for child in node]
        if not isinstance(node, dict):
            return node
        schema = {name: convert(child) for name, child in node.items() if name != "nullable"}
        if node.get("nullable"):
            schema["type"] = [schema["type"], "null"]
        return schema

    schemas = convert(SPEC["components"]["schemas"])
    declared = SPEC["paths"][route.removeprefix("GET ")]["get"]["responses"][str(status)]
    schema = {**declared["content"]["application/json"]["schema"], "components": {"schemas": schemas}}
    return Draft202012Validator(schema, format_checker=FormatChecker())


def mqtt(kind="telemetry", event_id="a-event", event_time="2026-12-01T00:04:30.000000002Z", **updates):
    event = {"ta_topic": f"thinkalpha/cnc-01/{kind}", "ta_received_ms": NOW // 1_000_000,
             "schema_version": 1, "machine_id": "cnc-01", "event_id": event_id, "event_time_utc": event_time}
    if kind == "telemetry":
        event.update(experiment_id="synthetic-example", stream_id="sync-01", block_seq=0,
                     window_start_utc="2026-12-01T00:04:29Z", window_end_utc="2026-12-01T00:04:30Z",
                     feature_config_id="baseline-v1", features={"Fx_rms": 12.75}, quality_flags=["SYNTHETIC"])
    else:
        event.update(state="online", backlog_blocks=0, disk_free_bytes=100, agent_version="0.1.0")
    return {**event, **updates}


class HttpApiTest(unittest.TestCase):
    def setUp(self):
        self.store = Mock()
        self.store.status.return_value = None
        self.store.telemetry.return_value = [], None
        self.store.complete_blocks.return_value = [], None
        self.cursors = Cursors(bytes(32))
        self.api = Api(self.store, PROJECT, ("cnc-01", "cnc-02"), {PRINCIPAL: ["cnc-01"]}, self.cursors,
                       max_page=50, clock=lambda: NOW)

    def expect(self, route, status=200, query="", **args):
        with patch("api.handler._api", return_value=self.api):
            result = lambda_handler(v2(route, query, **args), None)
        self.assertEqual(result["statusCode"], status, result)
        self.assertEqual(result["headers"]["cache-control"], "no-store")
        self.assertEqual(result["headers"]["x-request-id"], "abcde=")
        self.assertNotIn("access-control-allow-origin", result["headers"])
        body = json.loads(result["body"])
        schema_for(route, status).validate(body)
        return body["data"] if status == 200 else body["error"]["code"]

    def test_health_and_machine_scope(self):
        self.assertEqual(self.expect(HEALTH), {"status": "ok"})
        self.assertEqual(self.expect(ROOT), {"items": [{"machine_id": "cnc-01"}]})
        self.assertFalse(self.store.mock_calls)

    def test_missing_and_unapproved_authentication_context(self):
        for authorizer, code in [({"jwt": {"sub": PRINCIPAL}}, 401), ({}, 401),
                                 ({"iam": {"accountId": "000000000000", "userId": PRINCIPAL,
                                           "accessKey": "fake", "userArn": "arn:aws:iam::000000000000:user/x"}}, 403)]:
            request = v2(STATUS)
            request["requestContext"]["authorizer"] = authorizer
            self.assertEqual(self.api.handle(request)["statusCode"], code)
        self.assertFalse(self.store.mock_calls)

    def test_invalid_route_or_payload_version(self):
        for event in (v2("GET /v1/alerts"), {**v2(HEALTH), "version": "1.0"}, None):
            self.assertEqual(self.api.handle(event)["statusCode"], 404)

    def test_preflight_and_writes_get_no_cors_and_no_reads(self):
        for method in ("OPTIONS", "POST", "DELETE"):
            request = v2(STATUS)
            request["requestContext"]["http"]["method"] = method
            result = self.api.handle(request)
            self.assertEqual(result["statusCode"], 404)
            self.assertFalse([h for h in result["headers"] if h.startswith("access-control-")])
        self.assertFalse(self.store.mock_calls)

    def test_non_finite_stored_measurement_fails_closed(self):
        source = normalize(mqtt(), lambda: NOW // 1_000_000)
        source["payload"]["features"]["Fx_rms"] = Decimal("NaN")
        self.store.telemetry.return_value = [source], None
        self.assertEqual(self.expect(LATEST, 500), "INTERNAL_ERROR")

    def test_machine_authorization(self):
        self.assertEqual(self.expect(STATUS, 403, machine="cnc-02"), "FORBIDDEN")
        self.assertEqual(self.expect(STATUS, 404, machine="cnc-03"), "MACHINE_NOT_FOUND")
        for invalid in ("CNC_01", "a/b", "a#b", "", "x" * 65):
            self.assertEqual(self.expect(STATUS, 400, machine=invalid), "INVALID_MACHINE")
        self.assertFalse(self.store.mock_calls)

    def test_heartbeat_unknown_online_stale_and_lwt(self):
        self.assertEqual(self.expect(STATUS)["state"], "unknown")
        self.assertIsNone(self.expect(STATUS)["heartbeat"])
        for source, state in [(mqtt("status"), "online"),
                              (mqtt("status", event_time="2026-12-01T00:02:00Z"), "stale"),
                              (mqtt("status", event_time=None, state="offline"), "offline")]:
            self.store.status.return_value = normalize(source, lambda: NOW // 1_000_000)
            result = self.expect(STATUS)
            self.assertEqual(result["state"], state)
            self.assertNotIn("pk", result["heartbeat"])
            self.assertEqual(result["heartbeat"]["disk_free_bytes"], 100)
        self.assertIsNone(result["heartbeat"]["event_time_utc"])

    def test_validation_rejects_duplicate_unknown_limits_and_dates(self):
        for query, error in [("", "INVALID_TIMESTAMP"), (RANGE + "&from=x", "INVALID_QUERY"),
                             (RANGE + "&unsafe=true", "INVALID_QUERY"), (RANGE + "&limit=51", "INVALID_LIMIT"),
                             (RANGE + "&limit=0", "INVALID_LIMIT"), (RANGE + "&limit=1,2", "INVALID_LIMIT"),
                             ("from=2026-02-30T00:00:00Z&to=2026-03-02T00:00:00Z", "INVALID_TIMESTAMP"),
                             ("from=2026-12-01T00:00:00Z&to=2027-02-01T00:00:00Z", "INVALID_RANGE"),
                             ("from=2026-12-01T00:04:00Z&to=2026-12-01T00:00:00Z", "INVALID_RANGE")]:
            self.assertEqual(self.expect(HISTORY, 400, query), error)
        self.assertEqual(self.expect(BLOCKS, 400, experiment="bad/id"), "INVALID_EXPERIMENT")

    def test_empty_list_and_missing_latest(self):
        self.assertEqual(self.expect(HISTORY, query=RANGE), {"items": [], "next_cursor": None})
        self.assertEqual(self.expect(BLOCKS), {"items": [], "next_cursor": None})
        self.assertEqual(self.expect(LATEST, 404), "TELEMETRY_MISSING")

    def test_telemetry_decimal_units_and_allowed_fields(self):
        source = normalize(mqtt(), lambda: NOW // 1_000_000)
        source["payload"]["features"]["Unmapped"] = Decimal("1.00000000000000000000000000001")
        source["payload"]["private"] = "do not return"
        self.store.telemetry.return_value = [source], None
        result = self.expect(LATEST)
        self.assertEqual(result["features"]["Fx_rms"], {"value": "12.75", "unit": "N"})
        self.assertEqual(result["features"]["Unmapped"], {"value": "1.00000000000000000000000000001", "unit": None})
        self.assertEqual(result["quality_flags"], ["SYNTHETIC", "UNIT_UNREGISTERED"])
        self.assertNotIn("private", result)
        self.assertEqual(result["event_time_utc"], "2026-12-01T00:04:30.000000002Z")

    def test_filtered_latest_pages_and_read_budget(self):
        source = normalize(mqtt(), lambda: NOW // 1_000_000)
        position = source["telemetry_order"]
        self.store.telemetry.side_effect = [([], position), ([source], None)]
        self.assertEqual(self.expect(LATEST)["event_id"], "a-event")
        self.assertEqual(self.store.telemetry.call_args_list[-1].args[-1], position)
        self.store.telemetry.side_effect = [([], position)] * 4
        self.assertEqual(self.expect(LATEST, 503), "READ_LIMIT_REACHED")

    def test_cursor_is_scoped_to_query_and_signing_session(self):
        source = normalize(mqtt(), lambda: NOW // 1_000_000)
        self.store.telemetry.return_value = [], source["telemetry_order"]
        query = RANGE + "&limit=1"
        token = self.expect(HISTORY, query=query)["next_cursor"]
        self.assertTrue(token)
        self.store.telemetry.return_value = [source], None
        self.assertEqual(self.expect(HISTORY, query=query + "&cursor=" + token)["items"][0]["event_id"], "a-event")
        self.assertEqual(self.store.telemetry.call_args.args[-1], source["telemetry_order"])
        for altered, key in [(query + "&cursor=" + token + "a", "fake-session-1"),
                             (query.replace("limit=1", "limit=2") + "&cursor=" + token, "fake-session-1"),
                             (query.replace("00:05:00", "00:06:00") + "&cursor=" + token, "fake-session-1"),
                             (query + "&cursor=" + token, "fake-session-2")]:
            self.assertEqual(self.expect(HISTORY, 400, altered, key=key), "INVALID_CURSOR")
        self.api.clock = lambda: NOW + 900_000_000_000
        self.assertEqual(self.expect(HISTORY, 400, query + "&cursor=" + token), "INVALID_CURSOR")

    def test_block_projection_and_cursor_experiment_scope(self):
        manifest = json.loads(Path("tests/fixtures/manifest.json").read_text(encoding="utf-8"), parse_float=Decimal)
        self.store.complete_blocks.return_value = [{"manifest": manifest}], "sync-01#0000000000000000"
        result = self.expect(BLOCKS)
        self.assertNotIn("raw_key", result["items"][0])
        self.assertNotIn("pk", result["items"][0])
        self.assertEqual(result["items"][0]["sample_count"], 2)
        self.assertEqual(result["items"][0]["feed_rate"], {"value": "400", "unit": "mm/min"})
        token = result["next_cursor"]
        self.assertEqual(self.expect(BLOCKS, 400, "cursor=" + token, experiment="different"), "INVALID_CURSOR")

    def test_failures_are_sanitized_in_response_and_logs(self):
        detail = {"Error": {"Code": "ThrottlingException", "Message": "SECRET-CONFIG"}}
        self.store.status.side_effect = ClientError(detail, "GetItem")
        with self.assertLogs("api.handler") as log:
            self.assertEqual(self.expect(STATUS, 503), "SERVICE_UNAVAILABLE")
        self.assertNotIn("SECRET", "\n".join(log.output))
        self.assertNotIn("never-output", "\n".join(log.output))
        for failure in [RuntimeError("SECRET"), ClientError({"Error": {"Code": "AccessDeniedException"}}, "GetItem")]:
            self.store.status.side_effect = failure
            self.assertEqual(self.expect(STATUS, 500), "INTERNAL_ERROR")


class QueryTest(unittest.TestCase):
    def test_nanos_event_id_tie_and_numeric_block_order(self):
        older = normalize(mqtt(event_id="z-event", event_time="2026-12-01T00:04:30.000000001Z"),
                          lambda: NOW // 1_000_000)
        newer = normalize(mqtt(), lambda: NOW // 1_000_000)
        tie = normalize(mqtt(event_id="b-event"), lambda: NOW // 1_000_000)
        self.assertEqual(sorted([i["telemetry_order"] for i in [newer, older, tie]]),
                         [older["telemetry_order"], newer["telemetry_order"], tie["telemetry_order"]])
        manifest = {"machine_id": "cnc-01", "experiment_id": "example", "stream_id": "sync-01"}
        self.assertLess(block_index_fields({**manifest, "block_seq": 2})["experiment_order"],
                        block_index_fields({**manifest, "block_seq": 10})["experiment_order"])

    def test_history_filter_direction_range_and_resume_key(self):
        table = Mock()
        table.query.return_value = {"Items": [], "LastEvaluatedKey": {"telemetry_order": "next"}}
        order = telemetry_order(5, "event")
        self.assertEqual(ReadStore(Mock(), table, Mock()).telemetry("cnc-01", 0, 10, 5, 123, order), ([], "next"))
        args = table.query.call_args.kwargs
        self.assertEqual(args["FilterExpression"].get_expression()["values"][1], 123)
        self.assertEqual(args["KeyConditionExpression"].get_expression()["values"][1].get_expression()["values"][1:],
                         (telemetry_order(0, ""), telemetry_order(10, "")))
        self.assertFalse(args["ScanIndexForward"])
        self.assertEqual(args["ExclusiveStartKey"], {"pk": "MACHINE#cnc-01", "sk": "EVENT#event", "telemetry_order": order})
        self.assertEqual(args["Limit"], 5)
        table.scan.assert_not_called()

    def test_completed_blocks_are_restricted_to_exact_partition(self):
        table = Mock()
        table.query.return_value = {}
        position = "sync-01#0000000000000002"
        self.assertEqual(ReadStore(Mock(), Mock(), table).complete_blocks("cnc-01", "example", 25, position), ([], None))
        args = table.query.call_args.kwargs
        self.assertEqual(args["IndexName"], "BlocksByExperiment")
        self.assertTrue(args["ScanIndexForward"])
        self.assertEqual(args["ExclusiveStartKey"], {"pk": "cnc-01#example#sync-01", "sk": Decimal(2),
                                                     "experiment_pk": "cnc-01#example", "experiment_order": position})

    def test_writer_keeps_sparse_rows_and_original_keys(self):
        table = Mock()
        blocks = BlockTable(table)
        fixture = json.loads(Path("tests/fixtures/manifest.json").read_text(encoding="utf-8"))
        key = {"pk": "cnc-01#exp-001#sync-01", "sk": 0}
        blocks.finish(key, "token", fixture, "COMPLETE", None)
        args = table.update_item.call_args.kwargs
        self.assertEqual(args["Key"], key)
        self.assertEqual(args["ConditionExpression"], "lease_token = :token")
        self.assertEqual(args["ExpressionAttributeValues"][":experiment_pk"], "cnc-01#exp-001")
        blocks.finish(key, "token", fixture, "REJECTED", "RAW_CHECKSUM")
        self.assertNotIn(":experiment_pk", table.update_item.call_args.kwargs["ExpressionAttributeValues"])
        status = normalize(mqtt("status"), lambda: NOW // 1_000_000)
        self.assertNotIn("telemetry_order", status)
        self.assertEqual(status["sk"], "EVENT#a-event")

    def test_openapi_declares_all_routes_and_gateway_outcomes(self):
        from api.handler import ROUTES
        self.assertEqual(set(SPEC["paths"]), {route.removeprefix("GET ") for route in ROUTES})
        for path, path_item in SPEC["paths"].items():
            responses = path_item["get"]["responses"]
            self.assertTrue({"200", "400", "401", "403", "429", "500", "503"} <= set(responses))
            example = responses["200"]["content"]["application/json"].get("example")
            if example:
                schema_for("GET " + path, 200).validate(example)

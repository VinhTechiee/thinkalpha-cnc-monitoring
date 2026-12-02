"""Opt-in integration, contract and latency test for the deployed ThinkAlpha HTTP API.

Ingests a bounded SYNTHETIC dataset through the real pipeline (2 raw blocks, 12 telemetry messages, one heartbeat),
then calls the API with SigV4 using the caller's temporary credentials and compares the results with DynamoDB.
Credentials, signatures and request headers are never printed. The total number of API requests is capped.

    $env:THINKALPHA_CLOUD_TESTS = '1'
    python -B tests/api_integration.py --confirm-cloud-writes
"""

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import statistics
import sys
import time
from urllib.parse import urlencode
import urllib.error
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "cloud"), str(ROOT / "tests")]

import cloud_integration as ci  # noqa: E402

MAX_REQUESTS = 300
LATENCY_SAMPLES = 150


class Client:
    def __init__(self, session, base):
        from botocore.auth import SigV4Auth

        self.base = base.rstrip("/")
        self.credentials = session.get_credentials().get_frozen_credentials()
        self.signer = SigV4Auth
        self.count = 0

    def get(self, path, query=None, *, sign=True, tamper=False):
        from botocore.awsrequest import AWSRequest

        self.count += 1
        if self.count > MAX_REQUESTS:
            raise SystemExit("API request bound exceeded")
        url = self.base + path + ("?" + urlencode(query) if query else "")
        request = AWSRequest(method="GET", url=url)
        if sign:
            self.signer(self.credentials, "execute-api", ci.REGION).add_auth(request)
        headers = dict(request.headers)
        if tamper:
            headers["Authorization"] = headers["Authorization"][:-4] + "0000"
        started = time.perf_counter()
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=10) as response:
                status, body = response.status, response.read()
        except urllib.error.HTTPError as error:
            status, body = error.code, error.read()
        elapsed = (time.perf_counter() - started) * 1000
        try:
            document = json.loads(body)
        except ValueError:
            document = {"raw": body[:200].decode(errors="replace")}
        return status, document, elapsed, len(body)


def ingest(session, experiment):
    """Two COMPLETE raw blocks and 12 telemetry messages (5 s apart) through the deployed writers."""
    s3, ddb = session.client("s3"), session.client("dynamodb")
    blocks = ci.synthetic_blocks(experiment, 2)
    for raw, manifest in blocks:
        ci.put(s3, manifest["raw_key"], raw)
        ci.put(s3, ci.manifest_key(manifest), ci.encode(manifest))
    endpoint = session.client("iot").describe_domain_configuration(domainConfigurationName="iot:Data-ATS")["domainName"]
    data = session.client("iot-data", endpoint_url=f"https://{endpoint}")
    now = time.time_ns()
    telemetry = []
    for i in range(12):
        at = now - (60 - 5 * i) * 1_000_000_000
        event_id = f"{experiment}-t{i:02d}"
        telemetry.append(event_id)
        data.publish(topic=f"thinkalpha/{ci.MACHINE}/telemetry", qos=1, payload=json.dumps({
            "schema_version": 1, "machine_id": ci.MACHINE, "event_id": event_id, "event_time_utc": ci.utc(at),
            "experiment_id": experiment, "stream_id": ci.STREAM, "block_seq": i // 6,
            "window_start_utc": ci.utc(at - 1_000_000_000), "window_end_utc": ci.utc(at),
            "feature_config_id": "baseline-v1", "features": {"Fx_rms": 10 + i / 4}, "quality_flags": ["SYNTHETIC"]}).encode())
    data.publish(topic=f"thinkalpha/{ci.MACHINE}/status", qos=1, payload=json.dumps({
        "schema_version": 1, "machine_id": ci.MACHINE, "event_id": f"{experiment}-hb", "event_time_utc": ci.utc(time.time_ns()),
        "state": "online", "backlog_blocks": 0, "disk_free_bytes": 1_000_000_000, "agent_version": "synthetic-it"}).encode())
    for seq in (0, 1):
        ci.wait(f"block {seq}", lambda seq=seq: ci.final_state(ddb, experiment, seq), 300)

    def indexed():
        response = ddb.query(TableName=ci.TABLES["events"], IndexName="TelemetryByTime",
                             KeyConditionExpression="pk = :p AND telemetry_order > :o",
                             ExpressionAttributeValues={":p": {"S": f"MACHINE#{ci.MACHINE}"},
                                                        ":o": {"S": f"{now - 61_000_000_000 + 10**21:022d}"}})
        found = {item["payload"]["M"]["event_id"]["S"] for item in response["Items"]}
        return found if set(telemetry) <= found else None

    ci.wait("telemetry in index", indexed, 120, 3)
    return telemetry, now


def percentile(values, p):
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, round(p / 100 * (len(ordered) - 1)))]


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--confirm-cloud-writes", action="store_true")
    parser.add_argument("--experiment", help="reuse an earlier it-*-api ingest instead of writing new data")
    args = parser.parse_args()
    if args.experiment and not args.experiment.startswith("it-"):
        parser.error("Only synthetic it-* experiments are allowed")
    if os.environ.get("THINKALPHA_CLOUD_TESTS") != "1" or not args.confirm_cloud_writes:
        parser.error("Cloud tests need THINKALPHA_CLOUD_TESTS=1 and --confirm-cloud-writes")
    from test_http_api import schema_for

    session = ci.session()
    outputs = session.client("cloudformation").describe_stacks(StackName=ci.STACK)["Stacks"][0]["Outputs"]
    base = next(o["OutputValue"] for o in outputs if o["OutputKey"] == "HttpApiUrl")
    if args.experiment:
        # Reuse an earlier ingest: recover the 12 event IDs and the anchor time from the stored rows.
        experiment = args.experiment
        telemetry = [f"{experiment}-t{i:02d}" for i in range(12)]
        last = session.client("dynamodb").get_item(
            TableName=ci.TABLES["events"], ConsistentRead=True,
            Key={"pk": {"S": f"MACHINE#{ci.MACHINE}"}, "sk": {"S": f"EVENT#{telemetry[-1]}"}})["Item"]
        from validation_v1 import timestamp_ns
        now = timestamp_ns(last["payload"]["M"]["event_time_utc"]["S"]) + 5_000_000_000
    else:
        experiment = f"it-{datetime.now(timezone.utc):%Y%m%d%H%M%S}-api"
        telemetry, now = ingest(session, experiment)
    ddb = session.client("dynamodb")
    api = Client(session, base)
    machine = f"/v1/machines/{ci.MACHINE}"
    checks, contract, trace = {}, [], []

    def call(route, path, query=None, expect=200, **kw):
        status, body, ms, size = api.get(path, query, **kw)
        trace.append({"path": path.replace(experiment, "{exp}"), "status": status, "expected": expect,
                      "error": body.get("error", {}).get("code") if isinstance(body.get("error"), dict)
                      else body.get("message")})
        if status != expect:
            print(json.dumps(trace[-1]))
        if route:
            try:
                schema_for(route, status).validate(body)
                contract.append(True)
            except Exception as error:  # record, do not hide
                contract.append(f"{route} {status}: {type(error).__name__}")
        checks.setdefault("status_codes", []).append(status == expect)
        return status, body

    # Authentication
    checks["unsigned_rejected"] = call(None, "/v1/health", sign=False, expect=403)[0] == 403
    checks["bad_signature_rejected"] = call(None, "/v1/health", tamper=True, expect=403)[0] == 403
    checks["health"] = call("GET /v1/health", "/v1/health")[1].get("data") == {"status": "ok"}
    checks["machines"] = call("GET /v1/machines", "/v1/machines")[1]["data"]["items"] == [{"machine_id": ci.MACHINE}]
    checks["unknown_machine_404"] = call("GET /v1/machines/{machine_id}/status", "/v1/machines/cnc-02/status",
                                         expect=404)[1]["error"]["code"] == "MACHINE_NOT_FOUND"
    checks["invalid_machine_400"] = call("GET /v1/machines/{machine_id}/status", "/v1/machines/CNC_01/status",
                                         expect=400)[1]["error"]["code"] == "INVALID_MACHINE"

    # Status vs DynamoDB
    snapshot = ddb.get_item(TableName=ci.TABLES["metadata"], ConsistentRead=True,
                            Key={"pk": {"S": f"MACHINE#{ci.MACHINE}"}, "sk": {"S": "STATUS"}})["Item"]
    status = call("GET /v1/machines/{machine_id}/status", machine + "/status")[1]["data"]
    checks["status_matches_dynamodb"] = (status["heartbeat"]["event_id"] == snapshot["payload"]["M"]["event_id"]["S"]
                                         and status["state"] == "online")

    # Latest and history vs DynamoDB
    latest = call("GET /v1/machines/{machine_id}/telemetry/latest", machine + "/telemetry/latest")[1]["data"]
    checks["latest_is_newest"] = latest["event_id"] == telemetry[-1] and latest["features"]["Fx_rms"]["unit"] == "N"
    window = {"from": ci.utc(now - 70_000_000_000), "to": ci.utc(now + 1_000_000_000)}
    pages, seen, cursor = 0, [], None
    while True:
        query = {**window, "limit": "5", **({"cursor": cursor} if cursor else {})}
        body = call("GET /v1/machines/{machine_id}/telemetry", machine + "/telemetry", query)[1]["data"]
        pages += 1
        seen += body["items"]
        cursor = body["next_cursor"]
        if not cursor or pages > 10:
            break
    by_id = {item["event_id"]: item for item in seen}
    ours = [item["event_id"] for item in seen if item["event_id"].startswith(experiment)]
    checks["history_complete_and_newest_first"] = ours == list(reversed(telemetry))
    checks["history_paginated"] = pages >= 3
    stored = ddb.get_item(TableName=ci.TABLES["events"], ConsistentRead=True,
                          Key={"pk": {"S": f"MACHINE#{ci.MACHINE}"}, "sk": {"S": f"EVENT#{telemetry[3]}"}})["Item"]
    api_item = by_id[telemetry[3]]
    checks["value_matches_dynamodb"] = (
        api_item["features"]["Fx_rms"] == {"value": stored["payload"]["M"]["features"]["M"]["Fx_rms"]["N"], "unit": "N"}
        and api_item["received_at_utc"].startswith(stored["received_at_utc"]["S"][:-1])
        and api_item["experiment_id"] == experiment)
    first_page = call("GET /v1/machines/{machine_id}/telemetry", machine + "/telemetry", {**window, "limit": "5"})[1]["data"]
    tampered = first_page["next_cursor"][:-2] + ("AA" if not first_page["next_cursor"].endswith("AA") else "BB")
    checks["tampered_cursor_400"] = call("GET /v1/machines/{machine_id}/telemetry", machine + "/telemetry",
                                         {**window, "limit": "5", "cursor": tampered}, expect=400)[1]["error"]["code"] == "INVALID_CURSOR"
    checks["cursor_other_query_400"] = call("GET /v1/machines/{machine_id}/telemetry", machine + "/telemetry",
                                            {**window, "limit": "4", "cursor": first_page["next_cursor"]},
                                            expect=400)[1]["error"]["code"] == "INVALID_CURSOR"
    checks["invalid_range_400"] = call("GET /v1/machines/{machine_id}/telemetry", machine + "/telemetry",
                                       {"from": window["to"], "to": window["from"]}, expect=400)[1]["error"]["code"] == "INVALID_RANGE"

    # Blocks vs DynamoDB, two pages of one
    route = "GET /v1/machines/{machine_id}/experiments/{experiment_id}/blocks"
    path = f"{machine}/experiments/{experiment}/blocks"
    one = call(route, path, {"limit": "1"})[1]["data"]
    two = call(route, path, {"limit": "1", "cursor": one["next_cursor"]})[1]["data"]
    blocks = one["items"] + two["items"]
    rows = [ci.block_item(ddb, experiment, seq)["manifest"]["M"] for seq in (0, 1)]
    checks["blocks_match_dynamodb"] = ([(b["block_seq"], b["raw_sha256"], b["sample_count"]) for b in blocks]
                                       == [(int(r["block_seq"]["N"]), r["raw_sha256"]["S"], int(r["sample_count"]["N"])) for r in rows])
    older = call(route, f"{machine}/experiments/it-20261201123555-3f26/blocks", {"limit": "10"})[1]["data"]
    checks["pre_api_rows_not_indexed"] = older["items"] == []
    checks["status_codes"] = all(checks["status_codes"])
    checks["openapi_contract"] = all(result is True for result in contract)

    # Latency: bounded, paced below the 5 req/s stage limit
    routes = [("/v1/health", None), (machine + "/status", None), (machine + "/telemetry/latest", None),
              (machine + "/telemetry", {**window, "limit": "25"}), (path, {"limit": "10"})]
    latency, sizes, errors = {r: [] for r, _ in routes}, {r: [] for r, _ in routes}, 0
    for i in range(LATENCY_SAMPLES):
        route_path, query = routes[i % len(routes)]
        status, _, ms, size = api.get(route_path, query)
        errors += status != 200
        latency[route_path].append(ms)
        sizes[route_path].append(size)
        time.sleep(0.25)
    every = [ms for values in latency.values() for ms in values]
    perf = {"requests": LATENCY_SAMPLES, "http_errors": errors,
            "client_ms_all": {p: round(percentile(every, p), 1) for p in (50, 95, 99)},
            "client_ms_by_route": {r.replace(machine, "/v1/machines/{id}").replace(experiment, "{exp}"):
                                   {p: round(percentile(v, p), 1) for p in (50, 95)} for r, v in latency.items()},
            "max_response_bytes": {r.replace(machine, "/v1/machines/{id}").replace(experiment, "{exp}"): max(v)
                                   for r, v in sizes.items()}}
    evidence = {"experiment_id": experiment, "synthetic": True, "api_base": base, "api_requests": api.count,
                "history_pages": pages, "contract_failures": [c for c in contract if c is not True], "trace": trace,
                "checks": checks, "performance": perf}
    ci.save(experiment, "api", evidence)


if __name__ == "__main__":
    main()

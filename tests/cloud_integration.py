"""Opt-in ThinkAlpha cloud integration runner (Stage A ingestion).

Writes clearly labelled SYNTHETIC data (synthetic-v1 profile, experiment IDs starting with ``it-``) to the
dev raw bucket, the block queue (duplicate delivery only) and the IoT broker over the IAM HTTPS publish API.
It never deletes or overwrites objects, never purges queues and never prints credentials.

Usage (repository root, SAM bundled Python 3.13, profile ``thinkalpha``)::

    $env:THINKALPHA_CLOUD_TESTS = '1'
    python -B tests/cloud_integration.py raw --confirm-cloud-writes
    python -B tests/cloud_integration.py telemetry --confirm-cloud-writes
    python -B tests/cloud_integration.py raw-late --experiment it-... --confirm-cloud-writes

The file name does not match ``test*.py``, so ``unittest discover`` never runs it.
"""

import argparse
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import secrets
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "cloud")]

PROFILE, REGION, PROJECT = "thinkalpha", "ap-southeast-2", "907813424745"
BUCKET = "thinkalpha-raw-2026-vn01"
STACK = "thinkalpha-dev"
MACHINE, STREAM = "cnc-01", "sync-01"
TABLES = {"blocks": "thinkalpha-dev-blocks", "events": "thinkalpha-dev-events", "metadata": "thinkalpha-dev-metadata"}
LOGS = {"raw": "/aws/lambda/thinkalpha-dev-process-block", "mqtt": "/aws/lambda/thinkalpha-dev-ingest-mqtt"}
EVIDENCE = ROOT / "data" / "restricted" / "integration"
MAX_MESSAGES = 20


def session():
    import boto3

    s = boto3.Session(profile_name=PROFILE, region_name=REGION)
    if s.client("sts").get_caller_identity()["Account"] != PROJECT:
        raise SystemExit("Unexpected AWS project")
    return s


def utc(ns):
    seconds, fraction = divmod(ns, 1_000_000_000)
    whole = datetime.fromtimestamp(seconds, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")
    return f"{whole}.{fraction:09d}Z"


def wait(label, probe, timeout, interval=5):
    deadline = time.monotonic() + timeout
    while True:
        value = probe()
        if value is not None:
            return value
        if time.monotonic() > deadline:
            raise TimeoutError(label)
        time.sleep(interval)


def save(experiment, name, document):
    folder = EVIDENCE / experiment
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{name}.json").write_text(json.dumps(document, indent=2, default=str), encoding="utf-8")
    print(json.dumps(document, indent=2, default=str))


def log_codes(logs, group, start_ms, needle):
    events = logs.filter_log_events(logGroupName=group, startTime=start_ms, filterPattern=f'"{needle}"',
                                    limit=100).get("events", [])
    return sorted({e["message"].strip().split("\t")[-1] for e in events})


# ---------------------------------------------------------------- raw

def synthetic_blocks(experiment, count, start=None):
    from edge.acquisition import Capture, EXAMPLES
    from edge.spool import Spool

    document = json.loads((EXAMPLES / "experiment.v1.json").read_text(encoding="utf-8"))
    document["ExperimentId"] = experiment
    with tempfile.TemporaryDirectory() as temp, Spool(Path(temp) / "spool.sqlite3") as spool:
        capture = Capture(spool, document)
        # Sample values depend only on the sequence, so a fixed start reproduces identical bytes.
        capture.synthetic(count * capture.block_samples, start)
        return [(bytes(raw), json.loads(manifest)) for raw, manifest in spool.blocks(capture.stream)]


def encode(manifest):
    return json.dumps(manifest, separators=(",", ":")).encode()


def put(s3, key, body):
    """Create-only upload. On resume, an identical existing object is reused, never overwritten."""
    from botocore.exceptions import ClientError

    try:
        head = s3.head_object(Bucket=BUCKET, Key=key, ExpectedBucketOwner=PROJECT, ChecksumMode="ENABLED")
    except ClientError as error:
        if error.response["Error"]["Code"] not in ("404", "NoSuchKey", "NotFound"):
            raise
    else:
        existing = s3.get_object(Bucket=BUCKET, Key=key, VersionId=head["VersionId"], ExpectedBucketOwner=PROJECT)
        with existing["Body"] as stream:
            if stream.read() != body:
                raise SystemExit(f"Existing object differs from regenerated fixture: {key}")
        return head["VersionId"]
    return s3.put_object(Bucket=BUCKET, Key=key, Body=body, IfNoneMatch="*", ExpectedBucketOwner=PROJECT,
                         ContentType="application/json" if key.endswith(".json") else "text/csv")["VersionId"]


def manifest_key(manifest):
    return f"manifests/v1/{MACHINE}/{manifest['experiment_id']}/{STREAM}/{manifest['block_seq']}.json"


def block_item(ddb, experiment, seq, consistent=True):
    return ddb.get_item(TableName=TABLES["blocks"], ConsistentRead=consistent,
                        Key={"pk": {"S": f"{MACHINE}#{experiment}#{STREAM}"}, "sk": {"N": str(seq)}}).get("Item")


def final_state(ddb, experiment, seq):
    item = block_item(ddb, experiment, seq)
    return item if item and item["state"]["S"] in ("COMPLETE", "REJECTED") else None


def run_raw(args):
    from botocore.exceptions import ClientError

    s = session()
    s3, ddb, sqs, logs = (s.client(name) for name in ("s3", "dynamodb", "sqs", "logs"))
    start, start_ms = None, int(time.time() * 1000)
    if args.experiment:
        # Resume an interrupted run: regenerate byte-identical fixtures from the first manifest's start time.
        experiment = args.experiment
        first = s3.get_object(Bucket=BUCKET, Key=f"manifests/v1/{MACHINE}/{experiment}/{STREAM}/0.json",
                              ExpectedBucketOwner=PROJECT)
        start_ms = int(first["LastModified"].timestamp() * 1000) - 60_000
        with first["Body"] as stream:
            start = json.loads(stream.read())["start_utc"]
    else:
        experiment = f"it-{datetime.now(timezone.utc):%Y%m%d%H%M%S}-{secrets.token_hex(2)}"
    blocks = synthetic_blocks(experiment, 6, start)
    raw_csv = {m["block_seq"]: raw for raw, m in blocks}
    manifests = {m["block_seq"]: m for _, m in blocks}
    # Block 2: correct CSV, wrong checksum. Block 3: checksum-correct CSV with a broken sample sequence.
    manifests[2]["raw_sha256"] = "0" * 64
    broken = raw_csv[3].replace(f"\n{manifests[3]['first_sample_seq']},".encode(),
                                f"\n{manifests[3]['first_sample_seq'] + 7},".encode(), 1)
    raw_csv[3] = broken
    manifests[3].update(raw_bytes=len(broken), raw_sha256=sha256(broken).hexdigest())
    # Block 4: unsupported schema version, a non-recordable manifest that must end in the DLQ.
    manifests[4]["schema_version"] = 2
    evidence = {"experiment_id": experiment, "synthetic": True, "profile": "synthetic-v1", "uploads": {}}

    for seq in (0, 1, 2, 3):
        evidence["uploads"][seq] = {"csv_version": put(s3, manifests[seq]["raw_key"], raw_csv[seq]),
                                    "manifest_version": put(s3, manifest_key(manifests[seq]), encode(manifests[seq])),
                                    "samples": manifests[seq]["sample_count"], "raw_bytes": manifests[seq]["raw_bytes"]}
    evidence["uploads"][4] = {"manifest_version": put(s3, manifest_key(manifests[4]), encode(manifests[4]))}
    # Block 5: manifest first (out of order). The worker must fail transiently and retry after the CSV arrives.
    evidence["uploads"][5] = {"manifest_version": put(s3, manifest_key(manifests[5]), encode(manifests[5]))}
    # Without s3:ListBucket a missing key surfaces as AccessDenied (ClientError) rather than NoSuchKey.
    first_failure = wait("transient failure log", lambda: [code for code in log_codes(logs, LOGS["raw"], start_ms, "failed:")
                                                           if code.endswith(("AccessDenied", "ClientError", "NoSuchKey"))] or None, 240)
    evidence["uploads"][5]["csv_version"] = put(s3, manifests[5]["raw_key"], raw_csv[5])
    evidence["transient_first_failure"] = first_failure

    results = {}
    for seq in (0, 1, 2, 3):
        item = wait(f"block {seq}", lambda seq=seq: final_state(ddb, experiment, seq), 300)
        m = item["manifest"]["M"]
        results[seq] = {"state": item["state"]["S"], "reason": item.get("reason", {}).get("S"),
                        "sample_count": m["sample_count"]["N"], "raw_sha256": m["raw_sha256"]["S"],
                        "experiment_id": m["experiment_id"]["S"], "machine_id": m["machine_id"]["S"],
                        "daq_config_id": m["daq_config_id"]["S"]}
    evidence["results"] = results
    expected = {0: ("COMPLETE", None), 1: ("COMPLETE", None), 2: ("REJECTED", "RAW_CHECKSUM"),
                3: ("REJECTED", "SAMPLE_SEQUENCE")}
    evidence["checks"] = {f"block_{seq}": (results[seq]["state"], results[seq]["reason"]) == want
                          for seq, want in expected.items()}
    evidence["checks"]["complete_checksum_matches"] = all(
        results[seq]["raw_sha256"] == sha256(raw_csv[seq]).hexdigest() and results[seq]["sample_count"] == "10000"
        for seq in (0, 1))

    # Duplicate delivery of block 0 through the queue: must be acknowledged without changing the record.
    before = block_item(ddb, experiment, 0)
    queue_url = sqs.get_queue_url(QueueName="thinkalpha-dev-block-events")["QueueUrl"]
    record = {"eventSource": "aws:s3", "eventName": "ObjectCreated:Put",
              "s3": {"bucket": {"name": BUCKET}, "object": {"key": manifest_key(manifests[0]),
                                                           "versionId": evidence["uploads"][0]["manifest_version"]}}}
    sqs.send_message(QueueUrl=queue_url, MessageBody=json.dumps({"Records": [record]}))
    time.sleep(30)
    evidence["checks"]["duplicate_unchanged"] = block_item(ddb, experiment, 0) == before

    # Immutability guard: a conditional overwrite must fail with 412 and an unconditional PUT must be denied.
    guard = {}
    for label, extra in (("conditional", {"IfNoneMatch": "*"}), ("unconditional", {})):
        try:
            s3.put_object(Bucket=BUCKET, Key=manifests[0]["raw_key"], Body=b"x", ExpectedBucketOwner=PROJECT, **extra)
            guard[label] = "ACCEPTED"
        except ClientError as error:
            guard[label] = error.response["Error"]["Code"]
    evidence["overwrite_guard"] = guard
    evidence["checks"]["overwrite_rejected"] = guard == {"conditional": "PreconditionFailed",
                                                         "unconditional": "AccessDenied"}
    save(experiment, "raw", evidence)
    print(f"\nRun raw-late after ~35 minutes: --experiment {experiment}")


def run_raw_late(args):
    s = session()
    ddb, sqs, logs = (s.client(name) for name in ("dynamodb", "sqs", "logs"))
    experiment = args.experiment
    item = block_item(ddb, experiment, 5)
    dlq = sqs.get_queue_url(QueueName="thinkalpha-dev-block-dlq")["QueueUrl"]
    attrs = sqs.get_queue_attributes(QueueUrl=dlq, AttributeNames=["ApproximateNumberOfMessages"])["Attributes"]
    raw_attrs = sqs.get_queue_attributes(QueueUrl=sqs.get_queue_url(QueueName="thinkalpha-dev-block-events")["QueueUrl"],
                                         AttributeNames=["ApproximateNumberOfMessages",
                                                         "ApproximateNumberOfMessagesNotVisible"])["Attributes"]
    start = int((time.time() - 6 * 3600) * 1000)
    evidence = {"experiment_id": experiment, "block_5_after_retry": item and item["state"]["S"],
                "block_4_record": block_item(ddb, experiment, 4) is not None,
                "dlq_messages": int(attrs["ApproximateNumberOfMessages"]), "block_queue": raw_attrs,
                "raw_error_codes": log_codes(logs, LOGS["raw"], start, "failed")}
    evidence["checks"] = {"transient_recovered": evidence["block_5_after_retry"] == "COMPLETE",
                          "invalid_manifest_not_recorded": not evidence["block_4_record"],
                          "invalid_manifest_in_dlq": evidence["dlq_messages"] >= 1}
    save(experiment, "raw-late", evidence)


# ---------------------------------------------------------------- telemetry

def run_telemetry(args):
    s = session()
    iot = s.client("iot")
    endpoint = iot.describe_domain_configuration(domainConfigurationName="iot:Data-ATS")["domainName"]
    data = s.client("iot-data", endpoint_url=f"https://{endpoint}")
    ddb, logs, sqs = s.client("dynamodb"), s.client("logs"), s.client("sqs")
    experiment = args.experiment or f"it-{datetime.now(timezone.utc):%Y%m%d%H%M%S}-{secrets.token_hex(2)}"
    start_ms = int(time.time() * 1000) - 1000
    sent = 0

    def publish(kind, payload, machine=MACHINE):
        nonlocal sent
        sent += 1
        if sent > MAX_MESSAGES:
            raise SystemExit("Message bound exceeded")
        data.publish(topic=f"thinkalpha/{machine}/{kind}", qos=1, payload=json.dumps(payload).encode())

    def event(event_id):
        return ddb.get_item(TableName=TABLES["events"], ConsistentRead=True,
                            Key={"pk": {"S": f"MACHINE#{MACHINE}"}, "sk": {"S": f"EVENT#{event_id}"}}).get("Item")

    def status_snapshot():
        return ddb.get_item(TableName=TABLES["metadata"], ConsistentRead=True,
                            Key={"pk": {"S": f"MACHINE#{MACHINE}"}, "sk": {"S": "STATUS"}}).get("Item")

    def telemetry(event_id, at, rms):
        return {"schema_version": 1, "machine_id": MACHINE, "event_id": event_id, "event_time_utc": utc(at),
                "experiment_id": experiment, "stream_id": STREAM, "block_seq": 0,
                "window_start_utc": utc(at - 1_000_000_000), "window_end_utc": utc(at),
                "feature_config_id": "baseline-v1", "features": {"Fx_rms": rms}, "quality_flags": ["SYNTHETIC"]}

    def status(event_id, at, state="online"):
        return {"schema_version": 1, "machine_id": MACHINE, "event_id": event_id,
                "event_time_utc": None if at is None else utc(at), "state": state, "backlog_blocks": 0,
                "disk_free_bytes": 1_000_000_000, "agent_version": "synthetic-it"}

    now = time.time_ns()
    ids = {name: f"{experiment}-{name}" for name in ("t1", "t2", "t3", "s0", "s1", "se", "sf", "lwt", "s2", "mm")}
    for i, name in enumerate(("t1", "t2", "t3")):
        publish("telemetry", telemetry(ids[name], now - (30 - 10 * i) * 1_000_000_000, 10.5 + i))
    wait("telemetry stored", lambda: all(event(ids[n]) for n in ("t1", "t2", "t3")) or None, 60, 2)
    t1_before = event(ids["t1"])
    publish("telemetry", telemetry(ids["t1"], now - 30_000_000_000, 10.5))         # duplicate
    publish("telemetry", telemetry(ids["t1"], now - 30_000_000_000, 99.0))         # conflicting payload
    mismatch = telemetry(ids["mm"], now, 1.0)
    mismatch["machine_id"] = "cnc-02"
    publish("telemetry", mismatch)                                                 # topic/machine mismatch

    s1_at = now - 20_000_000_000
    publish("status", status(ids["s1"], s1_at))
    wait("status s1", lambda: event(ids["s1"]), 60, 2)
    publish("status", status(ids["s0"], now - 60_000_000_000))                    # older
    publish("status", status(ids["se"], s1_at))                                    # equal timestamp
    publish("status", status(ids["sf"], time.time_ns() + 120_000_000_000))         # future
    wait("older/equal stored", lambda: (event(ids["s0"]) and event(ids["se"])) or None, 60, 2)
    after_tie = status_snapshot()
    publish("status", status(ids["lwt"], None, "offline"))                         # LWT shape
    lwt = wait("lwt", lambda: event(ids["lwt"]), 60, 2)
    wait("offline snapshot", lambda: (status_snapshot() or {}).get("payload", {}).get("M", {})
         .get("state", {}).get("S") == "offline" or None, 60, 2)
    lwt_received = datetime.fromisoformat(lwt["received_at_utc"]["S"].replace("Z", "+00:00"))
    lwt_ns = int(lwt_received.timestamp()) * 1_000_000_000 + lwt_received.microsecond * 1000
    publish("status", status(ids["s2"], max(time.time_ns(), lwt_ns + 1_000_000_000)))
    wait("recovered snapshot", lambda: (status_snapshot() or {}).get("payload", {}).get("M", {})
         .get("event_id", {}).get("S") == ids["s2"] or None, 60, 2)
    time.sleep(15)

    t1 = event(ids["t1"])
    received_s = int(datetime.fromisoformat(t1["received_at_utc"]["S"].replace("Z", "+00:00")).timestamp())
    failures = sqs.get_queue_attributes(QueueUrl=sqs.get_queue_url(QueueName="thinkalpha-dev-ingest-failures")["QueueUrl"],
                                        AttributeNames=["ApproximateNumberOfMessages"])["Attributes"]
    rejected = log_codes(logs, LOGS["mqtt"], start_ms, "MQTT rejected")
    snapshot = status_snapshot()
    evidence = {"experiment_id": experiment, "synthetic": True, "route": "IAM HTTPS publish to Data-ATS (not device mTLS)",
                "messages_published": sent, "rejected_log_codes": rejected,
                "ingest_failure_queue": int(failures["ApproximateNumberOfMessages"]),
                "status_after_tie": after_tie["payload"]["M"]["event_id"]["S"],
                "final_status": {k: v.get("S") for k, v in snapshot["payload"]["M"].items() if "S" in v},
                "t1_ttl_days": (int(t1["expires_at"]["N"]) - received_s) / 86400}
    evidence["checks"] = {
        "telemetry_persisted": all(event(ids[n])["kind"]["S"] == "telemetry" for n in ("t1", "t2", "t3")),
        "broker_timestamp": "received_at_utc" in t1,
        "duplicate_and_conflict_unchanged": t1 == t1_before,
        "conflict_rejected": any("EVENT_ID_CONFLICT" in code for code in rejected),
        "machine_mismatch_rejected": event(ids["mm"]) is None and any("MQTT_TOPIC" in c for c in rejected),
        "older_status_kept_history_only": event(ids["s0"]) is not None and evidence["status_after_tie"] == ids["s1"],
        "equal_timestamp_first_wins": event(ids["se"]) is not None and evidence["status_after_tie"] == ids["s1"],
        "future_status_rejected": event(ids["sf"]) is None and any("STATUS_FUTURE_TIME" in c for c in rejected),
        "lwt_offline_then_recovered": snapshot["payload"]["M"]["event_id"]["S"] == ids["s2"],
        "event_ttl_30_days": evidence["t1_ttl_days"] == 30,
        "no_failure_queue_messages": evidence["ingest_failure_queue"] == 0,
    }
    save(experiment, "telemetry", evidence)


# ---------------------------------------------------------------- monitoring (Stage B)

def run_monitoring(args):
    """Dedup of an open outage, recovery after one heartbeat, then a new outage ID after the threshold."""
    s = session()
    ddb, cw, lam = s.client("dynamodb"), s.client("cloudwatch"), s.client("lambda")
    endpoint = s.client("iot").describe_domain_configuration(domainConfigurationName="iot:Data-ATS")["domainName"]
    data = s.client("iot-data", endpoint_url=f"https://{endpoint}")
    experiment = args.experiment or f"it-{datetime.now(timezone.utc):%Y%m%d%H%M%S}-{secrets.token_hex(2)}"
    threshold = int(lam.get_function_configuration(FunctionName="thinkalpha-dev-health-check")
                    ["Environment"]["Variables"]["OFFLINE_THRESHOLD_SECONDS"])

    def health():
        item = ddb.get_item(TableName=TABLES["metadata"], ConsistentRead=True,
                            Key={"pk": {"S": f"MACHINE#{MACHINE}"}, "sk": {"S": "OPERATIONAL_HEALTH"}}).get("Item", {})
        return {"alert_id": item.get("alert_id", {}).get("S"), "notified": item.get("notified", {}).get("BOOL"),
                "last_sent_ms": int(item["last_sent_ms"]["N"]) if "N" in item.get("last_sent_ms", {}) else None}

    started = datetime.now(timezone.utc)
    first = health()
    if not (first["notified"] and first["alert_id"]):
        raise SystemExit(f"Expected an open, notified outage before the test: {first}")
    time.sleep(150)  # at least two scheduled evaluations
    dedup = health()
    data.publish(topic=f"thinkalpha/{MACHINE}/status", qos=1, payload=json.dumps({
        "schema_version": 1, "machine_id": MACHINE, "event_id": f"{experiment}-hb", "event_time_utc": utc(time.time_ns()),
        "state": "online", "backlog_blocks": 0, "disk_free_bytes": 1_000_000_000,
        "agent_version": "synthetic-it"}).encode())
    recovered = wait("recovery", lambda: (lambda h: h if h["alert_id"] is None and not h["notified"] else None)(health()), 150)
    reopened = wait("new outage", lambda: (lambda h: h if h["notified"] and h["alert_id"] else None)(health()),
                    threshold + 150)
    end = datetime.now(timezone.utc) + timedelta(minutes=1)

    def metric(namespace, name, dims, stat="Sum"):
        points = cw.get_metric_statistics(Namespace=namespace, MetricName=name, Dimensions=dims, StartTime=started,
                                          EndTime=end, Period=60, Statistics=[stat])["Datapoints"]
        return sum(p[stat] for p in points)

    fn = [{"Name": "FunctionName", "Value": "thinkalpha-dev-health-check"}]
    evidence = {"experiment_id": experiment, "synthetic": True, "first": first, "after_two_cycles": dedup,
                "after_heartbeat": recovered, "new_outage": reopened,
                "health_invocations": metric("AWS/Lambda", "Invocations", fn),
                "health_errors": metric("AWS/Lambda", "Errors", fn),
                "sns_published_total": metric("AWS/SNS", "NumberOfMessagesPublished",
                                              [{"Name": "TopicName", "Value": "thinkalpha-dev-operational-alerts"}]),
                "sns_failed_total": metric("AWS/SNS", "NumberOfNotificationsFailed",
                                           [{"Name": "TopicName", "Value": "thinkalpha-dev-operational-alerts"}])}
    evidence["checks"] = {"open_outage_deduplicated": dedup == first,
                          "recovery_clears_episode": recovered["alert_id"] is None,
                          "new_outage_new_id": reopened["alert_id"] != first["alert_id"]
                          and reopened["last_sent_ms"] > first["last_sent_ms"],
                          "no_health_errors": evidence["health_errors"] == 0}
    save(experiment, "monitoring", evidence)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("phase", choices=["raw", "raw-late", "telemetry", "monitoring"])
    parser.add_argument("--experiment")
    parser.add_argument("--confirm-cloud-writes", action="store_true")
    args = parser.parse_args()
    if os.environ.get("THINKALPHA_CLOUD_TESTS") != "1" or not args.confirm_cloud_writes:
        parser.error("Cloud tests need THINKALPHA_CLOUD_TESTS=1 and --confirm-cloud-writes")
    if args.phase == "raw-late" and not (args.experiment or "").startswith("it-"):
        parser.error("raw-late needs --experiment it-...")
    if args.experiment and not args.experiment.startswith("it-"):
        parser.error("Only synthetic it-* experiments are allowed")
    {"raw": run_raw, "raw-late": run_raw_late, "telemetry": run_telemetry,
     "monitoring": run_monitoring}[args.phase](args)


if __name__ == "__main__":
    main()

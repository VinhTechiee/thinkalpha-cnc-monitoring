"""Prepare the two isolated index updates and the pinned HTTP API update."""

import argparse
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import re
from urllib.parse import urlparse
from zipfile import ZipFile

from samtranslator.yaml_helper import yaml_parse

from stage_a_release import BUCKET, OWNER, REGION, FUNCTIONS, digest, require, strip_package_markers


SOURCE = Path("infra/template.yaml")
BUILD = Path(".aws-sam/api-release/b2")
API_RESOURCES = ("ApiLogGroup", "ApiAccessLogGroup", "ApiRole", "ThinkAlphaHttpApi", "ApiFunction")
API_CODE = ("RawFunction", "TelemetryFunction", "ApiFunction")
INDEX = {"telemetry-index": ("Events", "TelemetryByTime"), "blocks-index": ("Blocks", "BlocksByExperiment")}


def read_template(path):
    return yaml_parse(path.read_text(encoding="utf-8-sig"))


def save(path, document):
    with path.open("x", encoding="utf-8", newline="\n") as stream:
        json.dump(document, stream, separators=(",", ":"))
        stream.write("\n")


def assert_pinned_stage_b(template):
    require("CodeUri" not in template["Globals"]["Function"], "Deployed template has a global CodeUri")
    for name in FUNCTIONS:
        code = template["Resources"][name]["Properties"]["CodeUri"]
        require(isinstance(code, dict) and code.get("Bucket") == BUCKET and code.get("Version") not in {None, "null", ""}
                and code.get("Key", "").startswith("thinkalpha-dev/phase02/"), f"No Stage A/B artifact pin for {name}")


def index_definition(source, table, index_name):
    properties = source["Resources"][table]["Properties"]
    index = properties["GlobalSecondaryIndexes"]["Fn::If"][1]
    require(len(index) == 1 and index[0]["IndexName"] == index_name, "Unexpected index definition")
    attributes = [item["Fn::If"][1] if "Fn::If" in item else item for item in properties["AttributeDefinitions"]]
    return attributes, index


def prepare(deployed, source, operation, output):
    assert_pinned_stage_b(deployed)
    if operation in INDEX:
        table, index_name = INDEX[operation]
        current = deployed["Resources"][table]["Properties"]
        desired = source["Resources"][table]["Properties"]
        require(current["KeySchema"] == desired["KeySchema"] and "GlobalSecondaryIndexes" not in current,
                f"Review the current {table} primary keys or indexes before proceeding")
        current["AttributeDefinitions"], current["GlobalSecondaryIndexes"] = index_definition(source, table, index_name)
        return deployed

    for table, name in INDEX.values():
        current = deployed["Resources"][table]["Properties"]
        attributes, indexes = index_definition(source, table, name)
        require(current.get("GlobalSecondaryIndexes") == indexes and current["AttributeDefinitions"] == attributes,
                f"The expected {table} GSI update must be complete first")
    build = read_template(BUILD / "template.yaml")
    for key in ("EnableTelemetryReadIndex", "EnableBlockReadIndex", "EnableHttpApi",
                "ApiReaderGrants", "ApiCursorKey", "ApiMaxPageSize"):
        deployed["Parameters"][key] = source["Parameters"][key]
    deployed["Rules"]["HttpApiReadiness"] = source["Rules"]["HttpApiReadiness"]
    deployed["Conditions"]["HttpApiEnabled"] = source["Conditions"]["HttpApiEnabled"]
    deployed["Outputs"]["HttpApiUrl"] = source["Outputs"]["HttpApiUrl"]
    for name in API_RESOURCES:
        require(name not in deployed["Resources"], f"{name} is already present")
        deployed["Resources"][name] = source["Resources"][name]
    for name in API_CODE:
        require(build["Resources"][name]["Properties"]["CodeUri"] == name, f"Unexpected build path for {name}")
        deployed["Resources"][name]["Properties"]["CodeUri"] = os.path.relpath(BUILD / name, output.parent).replace("\\", "/")
    return deployed


def pin_release(original, packaged, release, output):
    import boto3

    require(re.fullmatch(r"[0-9]{8}T[0-9]{6}Z-[a-f0-9]{8}", release), "Invalid release ID")
    prefix = f"thinkalpha-dev/api/{release}/"
    session = boto3.Session(profile_name="thinkalpha", region_name=REGION)
    require(session.client("sts").get_caller_identity()["Account"] == OWNER, "Unexpected AWS project")
    s3 = session.client("s3")
    strip_package_markers(packaged, original)
    evidence = {}
    for name in API_CODE:
        resource = packaged["Resources"][name]["Properties"]
        uri = urlparse(resource["CodeUri"])
        key = uri.path.removeprefix("/")
        require((uri.scheme, uri.netloc, uri.params, uri.query, uri.fragment) == ("s3", BUCKET, "", "", "")
                and key.startswith(prefix) and re.fullmatch(r"[a-f0-9]{32,64}(?:\.zip)?", key[len(prefix):]),
                f"Unexpected API artifact URI for {name}")
        head = s3.head_object(Bucket=BUCKET, Key=key, ExpectedBucketOwner=OWNER)
        version = head.get("VersionId")
        require(version not in {None, "null", ""} and head.get("ServerSideEncryption") == "AES256",
                f"Unexpected API artifact version or encryption for {name}")
        obj = s3.get_object(Bucket=BUCKET, Key=key, VersionId=version, ExpectedBucketOwner=OWNER)
        with obj["Body"] as stream:
            data = stream.read(40 * 1024 * 1024)
        require(len(data) == head["ContentLength"] < 40 * 1024 * 1024, f"Unexpected ZIP size for {name}")
        with ZipFile(BytesIO(data)) as zipped:
            files = [entry for entry in zipped.infolist() if not entry.is_dir()]
            contents = {entry.filename: sha256(zipped.read(entry)).hexdigest() for entry in files}
            require(len(files) == len(contents), f"Duplicate ZIP entries for {name}")
        package = BUILD / name
        reviewed = {p.relative_to(package).as_posix(): digest(p) for p in package.rglob("*") if p.is_file()}
        require(contents == reviewed, f"Unexpected built package content for {name}")
        artifact = {"version_id": version, "sha256": sha256(data).hexdigest(), "bytes": len(data)}
        require(key not in evidence or evidence[key] == artifact, f"Inconsistent artifact readback for {name}")
        evidence[key] = artifact
        resource["CodeUri"] = {"Bucket": BUCKET, "Key": key, "Version": version}
        original["Resources"][name]["Properties"]["CodeUri"] = resource["CodeUri"]
    versions = s3.list_object_versions(Bucket=BUCKET, Prefix=prefix, ExpectedBucketOwner=OWNER)
    actual = {(entry["Key"], entry["VersionId"]) for entry in versions.get("Versions", [])}
    require(not versions["IsTruncated"] and not versions.get("DeleteMarkers")
            and actual == {(key, record["version_id"]) for key, record in evidence.items()},
            "API release prefix contains unexpected objects, versions, or delete markers")
    require(original == packaged, "Packaging changed more than the approved API/writer code references")
    require(len(json.dumps(packaged, separators=(",", ":")).encode()) + 1 <= 51_200,
            "Pinned API template exceeds the inline size limit")
    save(output, packaged)
    save(output.with_name("api-artifact-evidence.json"), {"release": release, "bucket": BUCKET,
         "template_sha256": digest(output), "unique_artifact_count": len(evidence), "artifacts": evidence})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=[*INDEX, "api", "pin"])
    parser.add_argument("--base", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--packaged", type=Path)
    parser.add_argument("--release")
    args = parser.parse_args()
    if args.operation == "pin":
        if not args.packaged or not args.release:
            parser.error("pin requires --packaged and --release")
        pin_release(read_template(args.base), read_template(args.packaged), args.release, args.output)
    else:
        proposed = prepare(read_template(args.base), read_template(SOURCE), args.operation, args.output)
        save(args.output, proposed)


if __name__ == "__main__":
    main()

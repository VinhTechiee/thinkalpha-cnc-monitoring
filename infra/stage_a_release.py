"""Verify the reviewed Stage A inputs and pin packaged Lambda object versions."""

import argparse
from hashlib import file_digest, sha256
from io import BytesIO
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from urllib.parse import urlparse
from zipfile import ZipFile


BUCKET = "thinkalpha-artifacts-907813424745-ap-southeast-2"
OWNER = "907813424745"
REGION = "ap-southeast-2"
REVIEW = Path(".aws-sam/phase02/final-review/build")
FUNCTIONS = {"RawFunction": "raw_processor", "TelemetryFunction": "telemetry_processor",
             "HealthFunction": "health_check"}
BUILT_SHA = "bedb077ede2e8878381e06ec9959ea3adcbf5795e4d09b7768c8fbea4b8fd618"
SOURCE_SHA = "ac85f11fff61f315eeb14a8bd3eecf914764854bd20e41e7965395c88d8e7938"
ARCHIVE_SHA = "7de3e0ba18487c475a606cc32d56603f2b3f501959f67ef93d0d1d4ced9b5755"
MANIFEST_SHA = "7533498791210fe4d89bd396966971d09bb2bea8c5f17250312c322d61d00f00"
SECRET_PATTERN = re.compile(rb"-----BEGIN [A-Z ]*PRIVATE KEY-----|\b(?:AKIA|ASIA)[A-Z0-9]{16}\b")
ARCHIVE = Path("data/restricted/week45-change-set")
SDK_SAMPLE_FILES = {"botocore/data/sts/2011-06-15/examples-1.json",
                    "botocore/data/iam/2010-05-08/examples-1.json", "boto3/examples/cloudfront.rst"}


def digest(path):
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def require(condition, message):
    if not condition:
        raise ValueError(message)


def read_manifest(path):
    return {name: checksum for checksum, name in
            (line.split("  ", 1) for line in path.read_text(encoding="utf-8").splitlines())}


def verify_review():
    source = Path("infra/template.yaml")
    frozen_source = Path("data/restricted/stage-a-source.yaml")
    require(digest(REVIEW / "template.yaml") == BUILT_SHA, "Reviewed build template checksum changed")
    if not frozen_source.exists():
        require(digest(source) == SOURCE_SHA, "Reviewed source checksum changed")
        frozen_source.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, frozen_source)
    require(digest(frozen_source) == SOURCE_SHA, "Frozen Stage A source checksum changed")

    original = Path(os.environ["LOCALAPPDATA"]) / "Temp/ThinkAlpha-Stage-A-20261201-031717-423"
    kept = ARCHIVE if (ARCHIVE / "SHA256SUMS").exists() else original
    require(digest(kept / "SHA256SUMS") == ARCHIVE_SHA, "Week 45 checksum list changed")
    archive = read_manifest(kept / "SHA256SUMS")
    require(len(archive) == 6, "Week 45 archive is incomplete")
    ARCHIVE.mkdir(parents=True, exist_ok=True)
    for filename in [*archive, "SHA256SUMS", *(f"{name}-local-build.SHA256SUMS" for name in FUNCTIONS)]:
        supplied = kept / filename
        expected = archive.get(filename, ARCHIVE_SHA if filename == "SHA256SUMS" else MANIFEST_SHA)
        require(digest(supplied) == expected, f"Archive checksum changed for {filename}")
        retained = ARCHIVE / filename
        if not retained.exists():
            shutil.copyfile(supplied, retained)
        require(digest(retained) == expected, f"Retained checksum changed for {filename}")

    proposal = json.loads((ARCHIVE / "week45-describe-change-set.json").read_text(encoding="utf-8"))
    original_template = json.loads((ARCHIVE / "week45-get-template-original.json").read_text(encoding="utf-8"))
    for key, filename, count in (("Parameters", "week45-parameters.json", 3),
                                 ("Changes", "week45-resource-changes.json", 17)):
        separated = json.loads((ARCHIVE / filename).read_text(encoding="utf-8"))
        require(len(separated) == count and separated == proposal[key], f"Week 45 {key} mismatch")
    require(original_template["TemplateBody"].encode() == (ARCHIVE / "week45-template-original.yaml").read_bytes(),
            "Week 45 original template mismatch")

    for name, module in FUNCTIONS.items():
        package = REVIEW / name
        expected = read_manifest(ARCHIVE / f"{name}-local-build.SHA256SUMS")
        files = {p.relative_to(package).as_posix(): p for p in package.rglob("*") if p.is_file()}
        require(files.keys() == expected.keys(), f"Build paths changed for {name}")
        for relative, path in files.items():
            require(digest(path) == expected[relative], f"Build content changed for {name}/{relative}")
            forbidden = {".aws", ".git", ".env", "spool", "tests", ".venv", "node_modules"}
            require(not forbidden.intersection(path.relative_to(package).parts), f"Unexpected package path: {relative}")
            public_ca_bundle = relative == "botocore/cacert.pem"
            require(public_ca_bundle or path.suffix.lower() not in {".pem", ".key", ".p12", ".pfx", ".sqlite3"},
                    f"Unexpected package file type: {relative}")
            require(relative in SDK_SAMPLE_FILES or not SECRET_PATTERN.search(path.read_bytes()),
                    f"Potential secret marker in {relative}")
        probe = (f"import sys; sys.path.insert(0, {str(package.resolve())!r}); "
                 f"import {module}.handler as handler; import boto3, botocore; "
                 "assert callable(handler.lambda_handler); "
                 f"assert boto3.__file__.startswith({str(package.resolve())!r}); "
                 f"assert botocore.__file__.startswith({str(package.resolve())!r})")
        subprocess.run([sys.executable, "-B", "-c", probe], check=True)
        print(f"{name}: {len(files)} files, {sum(p.stat().st_size for p in files.values())} bytes, imports OK")
    print("Reviewed template hashes, function trees and Week 45 archive verified")


def prepare_package(directory):
    from samtranslator.yaml_helper import yaml_parse

    verify_review()
    template = yaml_parse((REVIEW / "template.yaml").read_text(encoding="utf-8"))
    # Explicit CodeUri overrides the global source path for every built function.
    del template["Globals"]["Function"]["CodeUri"]
    for name in FUNCTIONS:
        props = template["Resources"][name]["Properties"]
        require(props["CodeUri"] == name, f"Unexpected reviewed build path for {name}")
        props["CodeUri"] = os.path.relpath(REVIEW / name, directory).replace("\\", "/")
    directory.mkdir(parents=True, exist_ok=True)
    with (directory / "package-input.json").open("x", encoding="utf-8", newline="\n") as out:
        json.dump(template, out, indent=2)
    parameters = {"Environment": "dev", "ExistingDataBucketName": "thinkalpha-raw-2026-vn01",
                  "EnableMonitoring": "false", "EnableOperationalAlerts": "false", "AlertEmail": ""}
    with (directory / "parameters.json").open("x", encoding="utf-8", newline="\n") as out:
        json.dump([{"ParameterKey": key, "ParameterValue": value} for key, value in parameters.items()], out, indent=2)


def strip_package_markers(template, original):
    """Remove only the SamResourceId tags that sam package adds to non-function resources."""
    for name, resource in template["Resources"].items():
        metadata = resource.get("Metadata")
        reviewed = original["Resources"].get(name, {}).get("Metadata", {})
        if not isinstance(metadata, dict) or "SamResourceId" in reviewed:
            continue
        if metadata.get("SamResourceId") == name:
            del metadata["SamResourceId"]
            if not metadata and "Metadata" not in original["Resources"].get(name, {}):
                del resource["Metadata"]


def pin_package(release, directory):
    import boto3
    from samtranslator.yaml_helper import yaml_parse

    require(re.fullmatch(r"[0-9]{8}T[0-9]{6}Z-[a-f0-9]{8}", release), "Invalid release ID")
    prefix = f"thinkalpha-dev/phase02/{release}/"
    template = yaml_parse((directory / "packaged.yaml").read_text(encoding="utf-8"))
    original = yaml_parse((REVIEW / "template.yaml").read_text(encoding="utf-8"))
    global_function = template.get("Globals", {}).get("Function", {})
    original_global = original.get("Globals", {}).get("Function", {})
    require(all("CodeUri" in template["Resources"][name]["Properties"] for name in FUNCTIONS),
            "Expected explicit packaged CodeUri for every function")
    global_function.pop("CodeUri", None)
    original_global.pop("CodeUri", None)
    strip_package_markers(template, original)
    session = boto3.Session(profile_name="thinkalpha", region_name=REGION)
    require(session.client("sts").get_caller_identity()["Account"] == OWNER, "Unexpected AWS project")
    s3 = session.client("s3")
    records = {}
    for name in FUNCTIONS:
        packaged = template["Resources"][name]["Properties"]
        built = original["Resources"][name]["Properties"]
        uri = urlparse(packaged["CodeUri"])
        key = uri.path.removeprefix("/")
        require((uri.scheme, uri.netloc, uri.params, uri.query, uri.fragment) == ("s3", BUCKET, "", "", "")
                and key.startswith(prefix) and re.fullmatch(r"[a-f0-9]{32,64}(?:\.zip)?", key[len(prefix):]),
                f"Unexpected package URI for {name}")
        if key not in records:
            head = s3.head_object(Bucket=BUCKET, Key=key, ExpectedBucketOwner=OWNER)
            version = head.get("VersionId")
            require(version and version != "null" and head.get("ServerSideEncryption") == "AES256",
                    f"Unversioned or unexpected encryption on {key}")
            obj = s3.get_object(Bucket=BUCKET, Key=key, VersionId=version, ExpectedBucketOwner=OWNER)
            with obj["Body"] as body:
                data = body.read(40 * 1024 * 1024)
            require(len(data) == head["ContentLength"] < 40 * 1024 * 1024, f"Invalid ZIP length for {name}")
            with ZipFile(BytesIO(data)) as zipped:
                entries = [item for item in zipped.infolist() if not item.is_dir()]
                require(len(entries) == len({item.filename for item in entries}), "Duplicate ZIP entries")
                contents = {item.filename: sha256(zipped.read(item)).hexdigest() for item in entries}
            records[key] = {"version_id": version, "sha256": sha256(data).hexdigest(), "bytes": len(data),
                            "functions": [], "contents": contents}
        record = records[key]
        require(record["contents"] == read_manifest(ARCHIVE / f"{name}-local-build.SHA256SUMS"),
                f"Uploaded ZIP does not match the reviewed package {name}")
        record["functions"].append(name)
        packaged["CodeUri"] = {"Bucket": BUCKET, "Key": key, "Version": record["version_id"]}
        built["CodeUri"] = packaged["CodeUri"]
    require(template == original, "SAM packaging changed more than the approved CodeUri fields")
    versions = s3.list_object_versions(Bucket=BUCKET, Prefix=prefix, ExpectedBucketOwner=OWNER)
    actual = [(entry["Key"], entry["VersionId"]) for entry in versions.get("Versions", [])]
    require(not versions["IsTruncated"] and not versions.get("DeleteMarkers")
            and sorted(actual) == sorted((key, record["version_id"]) for key, record in records.items()),
            "Release prefix has unexpected objects, versions, or delete markers")
    for record in records.values():
        del record["contents"]
    pinned = json.dumps(template, separators=(",", ":")) + "\n"
    require(len(pinned.encode()) <= 51_200, "Pinned template exceeds CloudFormation TemplateBody size limit")
    with (directory / "pinned.json").open("x", encoding="utf-8", newline="\n") as out:
        out.write(pinned)
    evidence = {"release": release, "bucket": BUCKET, "unique_artifact_count": len(records),
                "template_sha256": sha256(pinned.encode()).hexdigest(), "artifacts": records}
    with (directory / "artifact-evidence.json").open("x", encoding="utf-8", newline="\n") as out:
        json.dump(evidence, out, indent=2)
    print(json.dumps(evidence, indent=2))


def patch_release(directory):
    """Apply the reviewed r3 deployment fixes to the pinned template without changing code pins.

    Attempt 1 failed because the project rejects Lambda MemorySize > 512. Attempt 2 failed because SQS
    accepts exactly one resource per queue-policy statement, so the DLQ receives its own policy.
    """
    source = directory / "pinned.json"
    template = json.loads(source.read_text(encoding="utf-8"))
    before = json.loads(source.read_text(encoding="utf-8"))
    params = template["Parameters"]
    params["RawLambdaMemoryMB"].update(Default=512, AllowedValues=[256, 512])
    params["TelemetryLambdaMemoryMB"].update(Default=512, AllowedValues=[256, 512])
    template["Globals"]["Function"]["MemorySize"] = 512
    resources = template["Resources"]
    block = resources["BlockQueuePolicy"]["Properties"]
    require(block["Queues"] == [{"Ref": "BlockQueue"}, {"Ref": "DeadLetterQueue"}], "Unexpected BlockQueuePolicy")
    deny = block["PolicyDocument"]["Statement"][0]
    require(deny["Effect"] == "Deny" and len(deny["Resource"]) == 2, "Unexpected BlockQueuePolicy deny")
    block["Queues"] = [{"Ref": "BlockQueue"}]
    deny["Resource"] = {"Fn::GetAtt": ["BlockQueue", "Arn"]}
    require("DeadLetterQueuePolicy" not in resources, "DeadLetterQueuePolicy already exists")
    resources["DeadLetterQueuePolicy"] = {"Type": "AWS::SQS::QueuePolicy", "Properties": {
        "Queues": [{"Ref": "DeadLetterQueue"}],
        "PolicyDocument": {"Version": "2012-10-17", "Statement": [{
            "Effect": "Deny", "Principal": "*", "Action": "sqs:*",
            "Resource": {"Fn::GetAtt": ["DeadLetterQueue", "Arn"]},
            "Condition": {"Bool": {"aws:SecureTransport": "false", "aws:PrincipalIsAWSService": "false"}}}]}}}
    for name in FUNCTIONS:
        require(template["Resources"][name]["Properties"]["CodeUri"] == before["Resources"][name]["Properties"]["CodeUri"],
                "Code pins must not change")
    changed = sorted(k for k in set(resources) | set(before["Resources"]) if resources.get(k) != before["Resources"].get(k))
    require(changed == ["BlockQueuePolicy", "DeadLetterQueuePolicy"], f"Unexpected resource changes {changed}")
    pinned = json.dumps(template, separators=(",", ":")) + "\n"
    with (directory / "pinned-r3.json").open("x", encoding="utf-8", newline="\n") as out:
        out.write(pinned)
    print("pinned-r3.json", sha256(pinned.encode()).hexdigest(), "changed resources:", changed)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--patch-r3", type=Path, metavar="RELEASE_DIRECTORY")
    modes.add_argument("--prepare-package", type=Path, metavar="RELEASE_DIRECTORY")
    modes.add_argument("--pin-release", nargs=2, metavar=("RELEASE_ID", "RELEASE_DIRECTORY"))
    args = parser.parse_args()
    if args.patch_r3:
        patch_release(args.patch_r3)
    elif args.pin_release:
        release, directory = args.pin_release
        pin_package(release, Path(directory))
    elif args.prepare_package:
        prepare_package(args.prepare_package)
    else:
        verify_review()


if __name__ == "__main__":
    main()

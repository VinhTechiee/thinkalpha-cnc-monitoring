"""Create a CloudFormation UPDATE Change Set, compare it to the expected actions and optionally execute it.

Execution happens only when the AWS-generated changes match exactly (logical IDs, actions, no replacement).
Parameters not overridden keep their previous values. NoEcho values are read from local files and never printed.
"""

import argparse
import json
from pathlib import Path
import sys
import time

import boto3

STACK, REGION, PROFILE, PROJECT = "thinkalpha-dev", "ap-southeast-2", "thinkalpha", "907813424745"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--name", required=True)
    parser.add_argument("--template", type=Path, required=True)
    parser.add_argument("--set", action="append", default=[], metavar="KEY=VALUE")
    parser.add_argument("--set-file", action="append", default=[], metavar="KEY=PATH")
    parser.add_argument("--expect-add", default="")
    parser.add_argument("--expect-modify", default="")
    parser.add_argument("--evidence", type=Path, required=True)
    parser.add_argument("--execute", action="store_true")
    args = parser.parse_args()

    session = boto3.Session(profile_name=PROFILE, region_name=REGION)
    if session.client("sts").get_caller_identity()["Account"] != PROJECT:
        sys.exit("Unexpected AWS project")
    cfn = session.client("cloudformation")
    body = args.template.read_text(encoding="utf-8")
    declared = json.loads(body)["Parameters"]
    live = {p["ParameterKey"] for p in cfn.describe_stacks(StackName=STACK)["Stacks"][0]["Parameters"]}
    overrides = dict(item.split("=", 1) for item in args.set)
    overrides |= {key: Path(path).read_text(encoding="utf-8").strip()
                  for key, path in (item.split("=", 1) for item in args.set_file)}
    params = []
    for key in declared:
        if key in overrides:
            params.append({"ParameterKey": key, "ParameterValue": overrides[key]})
        elif key in live:
            params.append({"ParameterKey": key, "UsePreviousValue": True})
    cfn.create_change_set(StackName=STACK, ChangeSetName=args.name, ChangeSetType="UPDATE", TemplateBody=body,
                          Parameters=params, Capabilities=["CAPABILITY_IAM"], ClientToken=args.name)
    cfn.get_waiter("change_set_create_complete").wait(StackName=STACK, ChangeSetName=args.name,
                                                      WaiterConfig={"Delay": 5, "MaxAttempts": 120})
    described = cfn.describe_change_set(StackName=STACK, ChangeSetName=args.name, IncludePropertyValues=True)
    described.pop("ResponseMetadata", None)
    args.evidence.parent.mkdir(parents=True, exist_ok=True)
    args.evidence.write_text(json.dumps(described, indent=1, default=str), encoding="utf-8")
    changes = [c["ResourceChange"] for c in described["Changes"]]
    actual = {(c["Action"], c["LogicalResourceId"]) for c in changes}
    expected = {("Add", x) for x in filter(None, args.expect_add.split(","))} | \
               {("Modify", x) for x in filter(None, args.expect_modify.split(","))}
    replacements = [c["LogicalResourceId"] for c in changes if c.get("Replacement") not in (None, "False")]
    ok = actual == expected and not replacements and described["ExecutionStatus"] == "AVAILABLE"
    print(json.dumps({"change_set": described["ChangeSetId"], "matches": ok, "replacements": replacements,
                      "unexpected": sorted(actual - expected), "missing": sorted(expected - actual)}, indent=1))
    if not ok:
        sys.exit("Change Set does not match the approved expectation; not executing")
    if not args.execute:
        return
    started = time.time()
    cfn.execute_change_set(ChangeSetName=described["ChangeSetId"])
    try:
        cfn.get_waiter("stack_update_complete").wait(StackName=STACK, WaiterConfig={"Delay": 10, "MaxAttempts": 180})
    finally:
        status = cfn.describe_stacks(StackName=STACK)["Stacks"][0]["StackStatus"]
        failures = [(e["LogicalResourceId"], e.get("ResourceStatusReason")) for e in
                    cfn.describe_stack_events(StackName=STACK)["StackEvents"]
                    if e["Timestamp"].timestamp() >= started - 5 and "FAILED" in e["ResourceStatus"]]
        print(json.dumps({"stack_status": status, "seconds": round(time.time() - started), "failures": failures},
                         indent=1, default=str))


if __name__ == "__main__":
    main()

"""Verify isolated change proposals and the SAM-transformed HTTP API offline."""

from copy import deepcopy
from graphlib import TopologicalSorter
from pathlib import Path
import re

import boto3
from samtranslator.parser.parser import Parser
from samtranslator.translator.translator import Translator

from api_rollout import API_CODE, BUILD, INDEX, SOURCE, prepare, read_template
from stage_a_release import BUCKET, REGION

# The template CloudFormation actually deployed for Stage A (attempt r3). Stage B only changes parameters.
DEPLOYED = Path("data/restricted/releases/20261201T084609Z-9eea1d06/pinned-r3.json")


EXPECTED_ROUTES = {"/v1/health", "/v1/machines", "/v1/machines/{machine_id}/status",
                   "/v1/machines/{machine_id}/telemetry/latest", "/v1/machines/{machine_id}/telemetry",
                   "/v1/machines/{machine_id}/experiments/{experiment_id}/blocks"}


def refs(node):
    if isinstance(node, list):
        for child in node:
            yield from refs(child)
    if isinstance(node, dict):
        for key, child in node.items():
            if key == "Ref":
                yield child
            elif key == "Fn::GetAtt":
                yield (child[0] if isinstance(child, list) else child).split(".")[0]
            elif key == "Fn::Sub":
                pattern, variables = (child, {}) if isinstance(child, str) else child
                yield from (var.split(".")[0] for var in re.findall(r"\$\{([^}]+)\}", pattern) if var not in variables)
                yield from refs(variables)
            else:
                yield from refs(child)


def transform(template, overrides):
    params = {name: info["Default"] for name, info in template["Parameters"].items()}
    session = boto3.Session(region_name=REGION, aws_access_key_id="offline", aws_secret_access_key="offline")
    sam = Translator({}, Parser(), boto_session=session)
    result = sam.translate(deepcopy(template), params | overrides)
    resources = result["Resources"]
    graph = {}
    for name, resource in resources.items():
        explicit = resource.get("DependsOn", [])
        dependencies = set([explicit] if isinstance(explicit, str) else explicit) | set(refs(resource["Properties"]))
        assert all(item in resources or item in params or item.startswith("AWS::") for item in dependencies), (name, dependencies)
        graph[name] = dependencies & resources.keys()
    list(TopologicalSorter(graph).static_order())
    return resources


def properties_changed(old, new):
    return {name for name in old.keys() & new.keys() if old[name] != new[name]}


def main():
    source = read_template(SOURCE)
    stage_b = read_template(DEPLOYED)
    overrides = {"ExistingDataBucketName": "thinkalpha-raw-2026-vn01", "EnableMonitoring": "true",
                 "EnableOperationalAlerts": "true"}
    previous = transform(stage_b, overrides)
    proposed = stage_b
    for step, (table, index) in INDEX.items():
        proposed = prepare(deepcopy(proposed), source, step, Path("offline.json"))
        transformed = transform(proposed, overrides)
        assert previous.keys() == transformed.keys() and properties_changed(previous, transformed) == {table}
        assert [i["IndexName"] for i in transformed[table]["Properties"]["GlobalSecondaryIndexes"]] == [index]
        assert transformed[table]["Properties"]["KeySchema"] == previous[table]["Properties"]["KeySchema"]
        assert transformed[table]["DeletionPolicy"] == transformed[table]["UpdateReplacePolicy"] == "Retain"
        print(f"{step}: modify only {table}, preserve primary keys and retain policy")
        previous = transformed

    final = prepare(deepcopy(proposed), source, "api", Path("offline.json"))
    for function in API_CODE:
        assert (BUILD / function).is_dir()
        final["Resources"][function]["Properties"]["CodeUri"] = {
            "Bucket": BUCKET, "Key": "thinkalpha-dev/api/offline/api.zip", "Version": "offline"}
    all_resources = transform(final, overrides | {"EnableTelemetryReadIndex": "true", "EnableBlockReadIndex": "true",
                                                 "EnableHttpApi": "true", "ApiCursorKey": "0" * 64,
                                                 "ApiReaderGrants": '{"AROAEXAMPLEPRINCIPAL1":["cnc-01"]}'})
    assert previous.keys() <= all_resources.keys()
    assert properties_changed(previous, all_resources) == {"RawFunction", "TelemetryFunction"}
    additions = all_resources.keys() - previous.keys()
    assert len(additions) == 12
    assert all_resources["ApiFunction"]["Properties"]["Runtime"] == "python3.13"
    assert all_resources["ApiFunction"]["Properties"]["Handler"] == "api.handler.lambda_handler"
    body = all_resources["ThinkAlphaHttpApi"]["Properties"]["Body"]
    assert set(body["paths"]) == EXPECTED_ROUTES
    schemes = body["components"]["securitySchemes"]
    assert schemes["AWS_IAM"]["x-amazon-apigateway-authtype"] == "awsSigv4"
    def enabled(node):
        # SAM wraps conditional-function routes in Fn::If [HttpApiEnabled, value, NoValue].
        while isinstance(node, dict) and list(node) == ["Fn::If"]:
            condition, value, _ = node["Fn::If"]
            assert condition == "HttpApiEnabled"
            node = value
        return node

    for operations in body["paths"].values():
        operation = enabled(enabled(operations)["get"])
        assert operation["security"] == [{"AWS_IAM": []}]
        assert operation["x-amazon-apigateway-integration"]["payloadFormatVersion"] == "2.0"
    assert "x-amazon-apigateway-cors" not in body
    permissions = [all_resources[name]["Properties"] for name in additions
                   if all_resources[name]["Type"] == "AWS::Lambda::Permission"]
    assert len(permissions) == 6 and all(p["Principal"] == "apigateway.amazonaws.com" for p in permissions)
    stage = next(all_resources[name]["Properties"] for name in additions
                 if all_resources[name]["Type"] == "AWS::ApiGatewayV2::Stage")
    assert stage["DefaultRouteSettings"] == {"ThrottlingBurstLimit": 10, "ThrottlingRateLimit": 5}
    policy = all_resources["ApiRole"]["Properties"]["Policies"][0]["PolicyDocument"]["Statement"]
    assert {statement["Action"] for statement in policy if isinstance(statement["Action"], str)} == {
        "dynamodb:GetItem", "dynamodb:Query"}
    print(f"API: {len(additions)} additions, modify only RawFunction and TelemetryFunction, six IAM GET routes")
    print("All processed dependency graphs are acyclic")


if __name__ == "__main__":
    main()

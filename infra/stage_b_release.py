"""Prepare the Stage B monitoring template from the deployed Stage A template.

Stage B attempt 1 (UsePreviousTemplate) failed because SNS rejects ``sns:*`` in a topic policy
("Policy statement action out of service scope"). This patch lists the topic-scoped actions explicitly.
Code pins and every other resource stay identical to the deployed template.
"""

import argparse
from hashlib import sha256
import json
from pathlib import Path

from stage_a_release import require

# Topic-scoped actions, matching the default SNS topic access policy.
TOPIC_ACTIONS = ["sns:AddPermission", "sns:DeleteTopic", "sns:GetTopicAttributes", "sns:ListSubscriptionsByTopic",
                 "sns:Publish", "sns:RemovePermission", "sns:SetTopicAttributes", "sns:Subscribe"]


def patch(template):
    before = json.loads(json.dumps(template))
    statements = template["Resources"]["OperationalAlertTopicPolicy"]["Properties"]["PolicyDocument"]["Statement"]
    deny = statements[0]
    require(deny["Effect"] == "Deny" and deny["Action"] == "sns:*", "Unexpected SNS deny statement")
    deny["Action"] = TOPIC_ACTIONS
    # Attempt 2: SNS also requires a unique Sid on every statement of a multi-statement topic policy.
    require(len(statements) == 2 and statements[1]["Effect"] == "Allow", "Unexpected SNS statements")
    statements[0] = {"Sid": "DenyInsecureTransport", **deny}
    statements[1] = {"Sid": "AllowThinkAlphaAlarms", **statements[1]}
    changed = sorted(k for k in template["Resources"] if template["Resources"][k] != before["Resources"][k])
    require(changed == ["OperationalAlertTopicPolicy"], f"Unexpected changes {changed}")
    require({k: v for k, v in template.items() if k != "Resources"} == {k: v for k, v in before.items() if k != "Resources"},
            "Only resources may change")
    return template


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--deployed", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    text = args.deployed.read_text(encoding="utf-8-sig")
    template = json.loads(text)
    template = json.loads(template) if isinstance(template, str) else template
    body = json.dumps(patch(template), separators=(",", ":")) + "\n"
    require(len(body.encode()) <= 51_200, "Template exceeds the inline size limit")
    with args.output.open("x", encoding="utf-8", newline="\n") as out:
        out.write(body)
    print(args.output, sha256(body.encode()).hexdigest())


if __name__ == "__main__":
    main()

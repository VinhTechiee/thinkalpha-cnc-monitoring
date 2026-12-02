# ThinkAlpha AWS console state

Review date 2026-12-01. Target profile `thinkalpha`, target stack `thinkalpha-dev`, configured Region `ap-southeast-2` (Asia Pacific, Sydney).

## Verified CLI evidence

| Check | Result |
| --- | --- |
| AWS CLI | Version 2.39.7 available on Windows. |
| Named profile and Region | After retrying outside the sandbox, `thinkalpha` was present and `aws configure get region --profile thinkalpha` returned `ap-southeast-2`. This is the local profile setting. |
| STS caller identity | `aws sts get-caller-identity --profile thinkalpha --region ap-southeast-2` reported an expired CLI session. No project ID or principal was returned. |
| IoT Data-ATS and Credential Provider | Endpoint addresses and prior provisioning remain unverified. `DescribeEndpoint` can create an endpoint on first use and was withheld under the read-only authorization. [AWS CLI endpoint behavior](https://docs.aws.amazon.com/cli/latest/reference/iot/describe-endpoint.html) |

## Unverified console state

- The earlier runbook reports `thinkalpha-dev` as `REVIEW_IN_PROGRESS` with a pending Week 45 change set. Current stack status, physical resources and change-set state remain unverified. [Historical deployment runbook](DEPLOYMENT_V2.md#L1)
- Ownership and Region of `thinkalpha-raw-2026-vn01`, bucket notifications and write restrictions, existing IoT Thing/certificate/policy/role alias and IAM roles, and live queues, functions, alarms and SNS delivery remain unverified. The three Lambda definitions and six default alarms are local SAM evidence. [Template](../infra/template.yaml) · [Progress tracker](PROGRESS_TRACKER.md)
- The selected Region, plan and spend status in AWS Settings remain unverified. Session expiry is the observed blocker.

## B2.1 next checks

1. With approval for interactive sign-in, refresh the existing `thinkalpha` CLI profile in Sydney and repeat STS. Compare the returned project ID with AWS Settings → View all projects → ThinkAlpha → Overview → Additional Info. Confirm the selected Region there and check the plan and spend status in AWS Settings → Billing. [AWS CLI sign-in](https://docs.aws.amazon.com/signin/latest/userguide/command-line-sign-in.html)
2. Confirm existing Data-ATS and Credential Provider addresses from provisioning records. Call `DescribeEndpoint` only after confirming the requested endpoint was already provisioned, or obtain approval for first-use provisioning. Record verification status here and retain endpoint values in the project's approved configuration location. [AWS CLI endpoint behavior](https://docs.aws.amazon.com/cli/latest/reference/iot/describe-endpoint.html)
3. With the intended project verified, use read-only stack, change-set, bucket and IoT inventory checks from the runbook. Preserve the Week 45 change set and the manually provisioned resources. AWS deployments, uploads and data-plane smoke tests require separate approval. [Read-only preflight](DEPLOYMENT_V2.md#L5)

AWS activity during the review was limited to local CLI configuration reads and the STS attempt.

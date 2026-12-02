# ThinkAlpha Step 09 · IoT policy and device authentication

**2026-12-01 · Policy `DEPLOYED` and verified by control-plane evaluation · Device mTLS and credential exchange `BLOCKED` (no device key on this workstation)**

## Existing identity (retained unchanged)

| Item | State |
| --- | --- |
| Thing | `cnc-01`, type `ThinkAlpha-CNC-Gateway`, attributes `gateway_model=SIMATIC-IPC427E` |
| Certificate | `39f4c6ea…3513fc7e26`, `ACTIVE`, valid 2026-11-24 → 2050-01-01, the only principal of `cnc-01` |
| Policy | `ThinkAlpha-CNC01-Policy`, the only attached policy |
| Role alias | `thinkalpha-edge-upload` → `thinkalpha-edge-upload-role`, 3,600 s. Trust is limited to `credentials.iot.amazonaws.com` with the exact alias ARN and source account. |
| Upload role permissions | `ThinkAlpha-Edge-S3-Upload-Policy`: `s3:PutObject` and `s3:GetObject` on `thinkalpha-raw-2026-vn01/raw/v1/cnc-01/*` and `/manifests/v1/cnc-01/*` only |
| Endpoints | Data-ATS `a2iquby1r1vg1o-ats.iot.ap-southeast-2.amazonaws.com` and Credential Provider `c3l2rw5h4qo02o.credentials.iot.ap-southeast-2.amazonaws.com` already exist as domain configurations `iot:Data-ATS` and `iot:CredentialProvider` (`ENABLED`). They were read with `DescribeDomainConfiguration`, so no endpoint was provisioned. |

## Policy correction

Before the change, the default was v1, which allowed `Connect client/CNC_01` and `Publish thinkalpha/CNC_01/telemetry`. That does not match the v1 contract (lowercase `cnc-01`, status topic) and lacks `AssumeRoleWithCertificate`. Non-default v2 (correct lowercase identity, no role alias) and v3 (legacy identity plus role alias) existed from 2026-11-24.

**v4 is now the default.** Source: [infra/iot/ThinkAlpha-CNC01-Policy.v4.json](../infra/iot/ThinkAlpha-CNC01-Policy.v4.json). The live document is archived in `data/restricted/gate-a3/iot-policy-live.json`.

- `iot:Connect` on `client/cnc-01` with `iot:Connection.Thing.IsAttached = true`.
- `iot:Publish` on `thinkalpha/cnc-01/{telemetry,status,alerts}` and on the named shadow `gateway-config` `get`/`update` topics.
- `iot:Subscribe`/`iot:Receive` on the five `gateway-config` response topics (`get/accepted|rejected`, `update/accepted|rejected|delta`).
- `iot:AssumeRoleWithCertificate` on `rolealias/thinkalpha-edge-upload` only.

The first attempt was rejected with `size exceeds hard limit (2048)`, and nothing changed. The submitted document merges statements that have the same effect and drops the `Sid` values, which brings it to 2,018 characters excluding whitespace. A script check confirmed that the 17 effective action/resource pairs are identical to the reviewed version. LWT uses the status topic, which is covered by the Publish grant. Retained messages are not used, so `iot:RetainPublish` is not granted.

Rollback: `aws iot set-default-policy-version --policy-name ThinkAlpha-CNC01-Policy --policy-version-id 1`. Versions 1–4 exist, against a limit of 5. Delete an unused version before any future change.

## Verification

`aws iot test-authorization` with the real certificate principal. Evidence: `data/restricted/gate-a3/test-authorization.txt`.

| Request (client `cnc-01`) | Decision |
| --- | --- |
| Connect `client/cnc-01` | ALLOWED |
| Publish telemetry / status / alerts for `cnc-01` | ALLOWED |
| Publish `gateway-config/update`, Subscribe `…/update/delta`, Receive `…/get/accepted` | ALLOWED |
| Publish `thinkalpha/cnc-02/telemetry`, `thinkalpha/CNC_01/telemetry` | IMPLICIT_DENY |
| Subscribe `thinkalpha/#`, Publish classic shadow `$aws/things/cnc-01/shadow/update` | IMPLICIT_DENY |
| Connect with legacy client ID `CNC_01` | IMPLICIT_DENY |

**Legacy migration:** any gateway build still using client ID `CNC_01` or topic `thinkalpha/CNC_01/telemetry` is now rejected. The gateway must use `cnc-01` and the v1 topics.

## Blocked tests

| Test | Status | Reason / how to complete |
| --- | --- | --- |
| MQTT/TLS mutual authentication with the device certificate | BLOCKED | The private key for cert `…3513fc7e26` is not on this workstation. The Downloads folder holds only certificates and public keys for other cert IDs. The certificate was not recreated. Run from the IPC427E: connect to the Data-ATS endpoint on 8883 with client ID `cnc-01`, then publish one status message. |
| Role-alias credential exchange | BLOCKED | On the IPC427E: `curl --cert device.pem.crt --key private.pem.key -H "x-amzn-iot-thingname: cnc-01" https://c3l2rw5h4qo02o.credentials.iot.ap-southeast-2.amazonaws.com/role-aliases/thinkalpha-edge-upload/credentials`. Do not print or log the response. |
| Scoped S3 upload and rejection of other prefixes | BLOCKED | Requires the temporary credentials above: a conditional PUT to `raw/v1/cnc-01/…` should succeed, and a PUT to `raw/v1/cnc-02/…` should get `AccessDenied`. |

Cloud routing of MQTT messages was verified separately using IAM HTTPS publish. That does not count as device authentication. See the [integration report](INGESTION_INTEGRATION_TEST_REPORT.md).

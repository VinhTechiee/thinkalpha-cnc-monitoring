# ThinkAlpha S3 artifact bucket creation report

**2026-12-01 · Created and verified**

Created the dedicated general-purpose S3 artifact bucket in Sydney and verified every approved setting. AWS writes were limited to creating the bucket and setting its HTTPS policy, versioning, and tags. New-bucket defaults supplied the verified ownership, public access block, and encryption settings. No objects or prefixes were created.

| Field | Result |
| --- | --- |
| AWS project | `907813424745`, confirmed by STS |
| AWS CLI profile | `thinkalpha` |
| STS principal | `arn:aws:sts::907813424745:assumed-role/AccountFullAccessRole/d47864c8-1061-7096-ef72-f8c98f2332d2` |
| Bucket | `thinkalpha-artifacts-907813424745-ap-southeast-2` |
| ARN | `arn:aws:s3:::thinkalpha-artifacts-907813424745-ap-southeast-2` |
| Verified Region | `ap-southeast-2` |
| Name and creation | Both pre-create `HeadBucket` probes returned `404`, and the Sydney bucket inventory contained no exact match. `CreateBucket` with `LocationConstraint=ap-southeast-2` succeeded and returned the exact ARN. |

## Verification commands and results

```powershell
aws sts get-caller-identity --profile thinkalpha --region ap-southeast-2
$cli = @('--profile','thinkalpha','--region','ap-southeast-2','--no-cli-pager','--output','json')
$target = @('--bucket','thinkalpha-artifacts-907813424745-ap-southeast-2','--expected-bucket-owner','907813424745')
```

STS exited `0` after sign-in. Each S3 readback below used `aws s3api <operation> @cli @target`. The owner constraint was applied to every bucket readback.

| S3 verification operation | CLI result | Verified state |
| --- | --- | --- |
| `head-bucket` | `0` | Expected owner, exact ARN, `BucketRegion=ap-southeast-2` |
| `get-bucket-location` | `0` | `LocationConstraint=ap-southeast-2` |
| `get-bucket-ownership-controls` | `0` | `BucketOwnerEnforced`, with ACLs disabled |
| `get-public-access-block` | `0` | `BlockPublicAcls`, `IgnorePublicAcls`, `BlockPublicPolicy`, and `RestrictPublicBuckets` all `true` |
| `get-bucket-encryption` | `0` | SSE-S3 `AES256`, with SSE-C blocked |
| `get-bucket-versioning` | `0` | `Enabled` |
| `get-bucket-policy` | `0` | One `DenyInsecureTransport` statement with both approved Boolean conditions |
| `get-bucket-policy-status` | `0` | `IsPublic=false` |
| `get-bucket-tagging` | `0` | `Project=ThinkAlpha`, `Environment=dev`, `Purpose=deployment-artifacts`, `ManagedBy=manual` |
| `get-bucket-notification-configuration` | `0` | Empty object `{}` |
| `get-bucket-lifecycle-configuration` | `254`, `NoSuchLifecycleConfiguration` | No lifecycle rules |
| `get-bucket-cors` | `254`, `NoSuchCORSConfiguration` | No CORS |
| `get-bucket-website` | `254`, `NoSuchWebsiteConfiguration` | Website hosting disabled |
| `get-bucket-replication` | `254`, `ReplicationConfigurationNotFoundError` | No replication |
| `get-object-lock-configuration` | `254`, `ObjectLockConfigurationNotFoundError` | Object Lock disabled |

The live policy denies `s3:*` for all principals on the bucket ARN and its object ARNs when both `aws:SecureTransport=false` and `aws:PrincipalIsAWSService=false`. The second condition exempts direct AWS service principals. The policy contains no allow statement.

## Verification notes

- The earlier identity check exited `255` because the profile was missing. Sign-in restored `thinkalpha`; the subsequent STS check returned the intended project and principal.
- The first owner-constrained read immediately after creation returned `404`. The read-only retry confirmed the ARN, owner, and Region before configuration resumed.
- The bulk verifier miscounted an empty PowerShell notification object. A second read and property enumeration independently confirmed an empty configuration. No settings were changed to address the readback.
- AWS recommends allowing 15 minutes after enabling versioning before subsequent object writes. Package upload and Change Set creation remain separate from this bucket setup. [Versioning propagation](https://docs.aws.amazon.com/AmazonS3/latest/userguide/manage-versioning-examples.html) · [Configuration review](S3_ARTIFACT_BUCKET_CONFIG_REVIEW.md)

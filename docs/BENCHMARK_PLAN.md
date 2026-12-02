# ThinkAlpha benchmark plan

Phase 1 provides cloud validation, operational alarms, a health evaluator and configuration examples. Use the definitions below for Group 4 integration. Establish hardware configuration, evidence and success thresholds with Groups 1–3 before reporting experimental results.

## Measurement interface

Record `experiment_id`, `machine_id`, `stream_id`, `block_seq` or `event_id`, stage, UTC time, local monotonic time where available, clock source, and clock uncertainty. Join stages with the v1 IDs. Record bytes and counts with a measurement window. Capture offset and uncertainty from a shared clock or synchronized reference before comparing timestamps across hosts. Exclude raw samples and credentials from metrics and operational logs.

| Signal | Measurable definition and source |
| --- | --- |
| Acquisition throughput | Count accepted samples per monotonic capture second per stream and record the original export bytes per second. |
| Sample loss and missing samples | Compare unique source sample counters or an independently logged reference count with the received count in the same interval. Report gaps and duplicates separately. Application-generated counters measure application continuity only. If the DAQ exposes no independent evidence, report hardware completeness as unknown. |
| Timing jitter | For successive hardware timestamps, compute actual interval minus nominal interval in ns. Report median, p95 absolute difference, and maximum by stream and rate. |
| Synchronization error | Compare corresponding events from a shared timing reference across streams after offset correction. Report residual absolute error and uncertainty per stream pair. Measure against a verified `MaxSyncErrorNs` only when available. |
| Upload latency | Time from durable block close to successful manifest PUT acknowledgement. Record raw PUT, manifest PUT, retries and backlog delay as separate stages. |
| MQTT delivery latency | Measure publish-to-PUBACK with the edge monotonic clock. Separately estimate device-event to broker receipt latency using synchronized UTC. Deduplicate by event ID. |
| Lambda processing | Use Lambda `Duration` and report p50/p95/p99 and timeout count. Correlate raw completion or telemetry write with queue age and decoded input IDs in restricted logs. |
| Dashboard latency | Time from acquisition or feature-window close to first render for the same ID. Record local and remote results separately once both displays exist. |
| Alert latency | For heartbeat alerts, report threshold crossing or a confirmed offline event to SNS publish and separately to operator receipt. Include scheduler cadence. |
| CPU, RAM and spool backlog | Sample process CPU, working set, pending block count, pending bytes, oldest unsent age and free disk over consistent intervals. |
| Network throughput | Count successfully transferred payload bytes over elapsed time, reporting wire overhead and retransmissions separately when available. |
| Offline recovery time | Link restored to oldest pending block accepted, then until the backlog returns to baseline while acquisition continues. Use spool and cloud correlation IDs. |

Carry clock-source and calibration IDs from the versioned DAQ profiles. Mark unknown calibration or synchronization explicitly. Classify saturation only against Group-verified limits in the channel's unit. Future cross-block reconciliation should use block and source sample ranges to distinguish a late arrival, duplicate, overlap or confirmed gap. Keep a gap provisional during the out-of-order window. [DAQ configuration](../edge/config/README.md)

## Test sequence

1. **Local fixtures.** Exercise exact hashes, invalid numbers and timestamps, duplicate and conflicting IDs, and health cutoff, retry and cooldown. Use generated blocks at the intended byte boundaries to measure per-block and per-batch worker time. Record memory, hardware and runtime when publishing benchmark numbers.
2. **DAQ characterization.** After hardware-owner approval, run each enabled force, vibration, acoustic and temperature stream with the validated rate, ranges and timing reference. Determine sustained export rate, missing source counters, rollover and relative clock drift. Archive the calibration procedure and its version separately from the v1 payloads.
3. **Failure and recovery.** Once the edge uploader is available, test slow writes, incomplete exports, duplicate notification, offline replay, process restart, disk pressure and a crash between raw and manifest writes. Test a 10-second or 16 MiB gateway block boundary using actual row widths. Confirm that spool writes and continued acquisition are independent of network transmission.
4. **Approved dev integration.** Verify S3/SQS/DynamoDB and IoT/Lambda/SNS using the dev setup. Exercise delayed arrivals, async failure capture, queue redrive and heartbeat outage recovery. Record queue backlog under realistic replay, Lambda memory/runtime and message receipt timestamps.
5. **Long run and reporting.** Pre-register duration, rates, configurations, selection policy and acceptance thresholds. Save counts, p50/p95/p99 where meaningful, clock uncertainty, dropped sample evidence and failure intervals. Keep results from synthetic, bench, and machining runs distinct. Treat ThinkAlpha as monitoring and research infrastructure.

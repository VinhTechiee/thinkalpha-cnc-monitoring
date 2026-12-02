# ThinkAlpha edge configuration v1

The versioned JSON examples are offline configuration inputs for the planned IPC427E gateway. The AWS ingest paths continue to use the existing Data Contract v1. [JSON Schema Draft 2020-12](https://json-schema.org/draft/2020-12) · [ThinkAlpha Data Contract v1](../../contracts/v1/README.md)

| Configuration | Schema | Example |
| --- | --- | --- |
| DAQ profiles for force, vibration, acoustic, and temperature streams | [DAQ profile schema](schemas/daq-profile.v1.schema.json) | [DAQ profiles](examples/daq-profiles.v1.json) |
| Experiment and machining metadata | [Experiment schema](schemas/experiment.v1.schema.json) | [Synthetic experiment](examples/experiment.v1.json) |
| Gateway capture, upload, and replay settings | [Gateway schema](schemas/edge-gateway.v1.schema.json) | [Gateway settings](examples/edge-gateway.v1.json) |
| Signal-processing and model selection | [Feature schema](schemas/feature-config.v1.schema.json) | [TPF configuration](examples/feature-config.v1.json) |

## DAQ and sensor profiles

Each stream carries its own `SampleRateHz`, ordered `Channels`, per-channel `Unit`, `SensorId`, and `DaqConfigId`. The three GSV-8DS force candidates specify 500, 1,000, or 12,000 Hz and Fx/Fy/Fz in N. All hardware candidates have `Enabled: false`. The configured synthetic fixture remains `synthetic-v1` at 1,000 Hz with its existing channels and exact timestamp tolerance.

Null marks unavailable characterization. Group 1 supplies force calibration, range, and measurement accuracy. Group 3 supplies vibration and temperature acquisition settings, usable ranges, and quality evidence. Group 4 records acoustic configuration and integrates the clock and synchronization evidence. A `CalibrationId` identifies the approved calibration procedure and any matrix supplied for that procedure. Matrix shape, channel order and transformations come from the calibration owner. Each supplied sensor range uses the corresponding channel's output unit. Saturation decisions require a verified range with a reviewed minimum and maximum.

`TimestampToleranceNs` limits interval error within one stream. `MaxSyncErrorNs` is a separate alignment budget for streams in the same `SyncGroupId`. `ClockSourceId` identifies the originating clock. These fields describe configuration, and measured sample alignment requires evidence from the clocks or a common timing reference. An enabled stream needs an actual rate and within-stream timestamp tolerance. Acoustic channels reported in Pa also need an approved calibration ID. Each enabled physical stream should use a unique `MachineId` and `StreamId` pair.

After approval, project the enabled profile into the existing cloud `DaqConfigs` map keyed by `DaqConfigId`. Map `SampleRateHz` to `sample_rate_hz`, `TimestampToleranceNs` to `tolerance_ns`, and `Channels` to `channels`. For profiles with an acoustic channel, `Unit.acoustic` supplies `acoustic_unit`. The richer edge metadata stays with the versioned configuration.

## Experiment metadata and feature processing

The experiment file is a sidecar. [The metadata helper](../experiment_metadata.py) projects the six common fields into the existing raw manifest. The remaining metadata stays in the sidecar under the experiment ID. `ToolWearVBMm` is optional and reserved for experimentally measured labels. The synthetic example omits it.

The implemented feature calculation is nominal tooth passing frequency in Hz, computed as spindle speed in rpm times tooth count divided by 60. Missing inputs produce no result. A known stopped spindle yields 0 Hz. The value describes the configured cutting condition. An FFT can later provide independent spectral evidence.

The feature schema can describe Mean, RMS, Peak, PeakToPeak, Kurtosis, FFT, PSD, TPF, and cutting segmentation. Group 2 algorithms should accept channel samples and timestamps for a half-open feature window, stream rate and units, filter and feature configuration IDs, and quality flags. Their output should identify the algorithm or model version, output units and quality flags. Edge telemetry can send scalar values through the v1 `features` map. Spectral arrays require a separate artifact interface. Filter design, windowing conventions, segmentation policies, and model versions await Group 2 validation and integration.

## Gateway policy

The gateway example uses 10-second or 16 MiB blocks, 1-second feature and telemetry intervals, a 60-second heartbeat, QoS 1, and 30-second MQTT keep-alive. The local spool budget is capped at 10 GiB only where disk capacity permits while preserving 15% free. A future loader must check that retry intervals are ordered, spool capacity fits the machine, and the edge feature window matches the selected FeatureConfig.

| Raw upload mode | Intended use |
| --- | --- |
| `selected` | Normal operations. Retain raw blocks locally and upload the subset selected by the operator or experiment. |
| `all` | Controlled experiments with measured bandwidth and enough storage. |
| `on_event` | Retain raw blocks locally and upload event-related blocks when an approved trigger exists. |

Capture writes to local storage independently from the network upload and replay workers. The replay workers will apply reconnect and backoff settings after the durable write. The example keeps the future local dashboard disabled.

## Offline checks

Install the optional schema-test dependency with `python -m pip install -r edge/config/requirements-test.txt` and run `python -m unittest discover -s tests -p test_configuration.py -v` from the repository root. This runs the schema and metadata tests without AWS credentials.

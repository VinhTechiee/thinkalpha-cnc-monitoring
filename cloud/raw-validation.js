'use strict';

const { check, object, id, uint, number, sha256, timestamp, InvalidData } = require('./validation');

const MAX_RAW = 32 * 1024 * 1024;
const MAX_MANIFEST = 16 * 1024;
const units = { Fx: 'N', Fy: 'N', Fz: 'N', ax: 'm/s^2', ay: 'm/s^2', az: 'm/s^2',
  acoustic: 'V', temperature: 'degC' };

function validateManifest(m, key, daqConfigs) {
  check(object(m) && m.schema_version === 1, 'MANIFEST_VERSION');
  for (const field of ['machine_id', 'experiment_id', 'stream_id', 'tool_id',
    'daq_config_id', 'feature_config_id']) check(id(m[field]), field);
  for (const field of ['block_seq', 'first_sample_seq', 'last_sample_seq', 'sample_count',
    'raw_bytes']) check(uint(m[field]), field);
  for (const field of ['spindle_speed', 'feed_rate', 'depth_of_cut', 'width_of_cut']) {
    check(number(m[field]) && m[field] >= 0, field);
  }
  check(number(m.nominal_sample_rate_hz) && m.nominal_sample_rate_hz > 0, 'SAMPLE_RATE');
  check(m.sample_count > 0 && m.last_sample_seq - m.first_sample_seq === m.sample_count - 1 &&
    (m.block_seq !== 0 || m.first_sample_seq === 0), 'SEQUENCE_RANGE');
  check(m.raw_bytes > 0 && m.raw_bytes <= MAX_RAW && typeof m.raw_sha256 === 'string' &&
    /^[0-9a-f]{64}$/.test(m.raw_sha256), 'RAW_DESCRIPTOR');
  const start = timestamp(m.start_utc, true);
  const end = timestamp(m.end_utc, true);
  check(m.sample_count === 1 ? start === end : start < end, 'BLOCK_TIME_RANGE');
  const path = [m.machine_id, m.experiment_id, m.stream_id, m.block_seq].join('/');
  check(key === 'manifests/v1/' + path + '.json' && m.raw_key === 'raw/v1/' + path + '.csv', 'OBJECT_KEY');
  check(object(m.channel_units), 'CHANNEL_UNITS');
  const channels = Object.keys(units).filter(channel => Object.hasOwn(m.channel_units, channel));
  check(channels.length > 0 && channels.length === Object.keys(m.channel_units).length, 'CHANNELS');
  const config = Object.hasOwn(daqConfigs, m.daq_config_id) && daqConfigs[m.daq_config_id];
  check(config && uint(config.tolerance_ns) && config.sample_rate_hz === m.nominal_sample_rate_hz &&
    Array.isArray(config.channels) && config.channels.join(',') === channels.join(','), 'DAQ_CONFIG');
  for (const channel of channels) {
    const expected = channel === 'acoustic' ? config.acoustic_unit : units[channel];
    check((channel !== 'acoustic' || ['V', 'Pa'].includes(expected)) &&
      m.channel_units[channel] === expected, 'CHANNEL_UNITS');
  }
  const period = Math.round(1e9 / m.nominal_sample_rate_hz);
  check(Number.isSafeInteger(period) && period > 0, 'SAMPLE_PERIOD');
  return { channels, period: BigInt(period), tolerance: BigInt(config.tolerance_ns) };
}

function validateCsv(bytes, m, { channels, period, tolerance }) {
  check(bytes.length === m.raw_bytes, 'RAW_SIZE');
  check(sha256(bytes) === m.raw_sha256, 'RAW_CHECKSUM');
  let text;
  try {
    text = new TextDecoder('utf-8', { fatal: true, ignoreBOM: true }).decode(bytes);
  } catch {
    throw new InvalidData('CSV_ENCODING');
  }
  const lines = text.split(/\r?\n/);
  if (lines.at(-1) === '') lines.pop();
  check(lines[0] === ['sample_seq', 'timestamp_utc', ...channels].join(','), 'CSV_HEADER');
  check(lines.length - 1 === m.sample_count, 'RECORD_COUNT');
  let previous;
  for (let i = 1; i < lines.length; i++) {
    const [sequence, time, ...values] = lines[i].split(',');
    check(sequence === String(m.first_sample_seq + (i - 1)), 'SAMPLE_SEQUENCE');
    const current = timestamp(time, true);
    if (i === 1) check(time === m.start_utc, 'CSV_START');
    if (i === m.sample_count) check(time === m.end_utc, 'CSV_END');
    if (previous !== undefined) {
      const delta = current - previous;
      check(delta > 0n && delta >= period - tolerance && delta <= period + tolerance, 'CSV_TIMING');
    }
    previous = current;
    check(values.length === channels.length && values.every(value =>
      /^-?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?$/.test(value) &&
      Number.isFinite(Number(value))), 'CSV_VALUES');
  }
}

module.exports = { MAX_RAW, MAX_MANIFEST, validateManifest, validateCsv };

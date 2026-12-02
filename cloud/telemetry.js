'use strict';

const { check, object, id, uint, number, timestamp, InvalidData } = require('./validation');

function normalize(event, now) {
  check(object(event), 'MQTT_EVENT');
  const topic = typeof event.ta_topic === 'string' &&
    /^thinkalpha\/([a-z0-9-]{1,64})\/(telemetry|status)$/.exec(event.ta_topic);
  check(topic && topic[1] === event.machine_id, 'MQTT_TOPIC');
  const kind = topic[2];
  check(event.schema_version === 1 && id(event.event_id), 'MQTT_SCHEMA');
  const payload = { schema_version: 1, machine_id: topic[1], event_id: event.event_id,
    event_time_utc: event.event_time_utc };
  const received = event.ta_received_ms ?? now();
  check(uint(received) && received < 253402300800000, 'MQTT_RECEIVED_TIME');
  const receivedAt = new Date(received).toISOString();
  let ordering;
  if (kind === 'telemetry') {
    timestamp(event.event_time_utc);
    const start = timestamp(event.window_start_utc);
    const end = timestamp(event.window_end_utc);
    check(start < end && id(event.experiment_id) && id(event.stream_id) &&
      id(event.feature_config_id) && uint(event.block_seq), 'TELEMETRY_METADATA');
    check(object(event.features) && Object.entries(event.features).every(([name, value]) =>
      /^[A-Za-z][A-Za-z0-9_]{0,63}$/.test(name) && number(value)), 'FEATURES');
    check(Array.isArray(event.quality_flags) && event.quality_flags.every(flag =>
      typeof flag === 'string' && /^[A-Za-z0-9_-]{1,64}$/.test(flag)), 'QUALITY_FLAGS');
    for (const field of ['experiment_id', 'stream_id', 'block_seq', 'window_start_utc',
      'window_end_utc', 'feature_config_id', 'features', 'quality_flags']) payload[field] = event[field];
  } else {
    check(['online', 'offline'].includes(event.state) && uint(event.backlog_blocks) &&
      uint(event.disk_free_bytes) && typeof event.agent_version === 'string' &&
      /^[A-Za-z0-9.+-]{1,64}$/.test(event.agent_version), 'STATUS_METADATA');
    const time = event.event_time_utc === null && event.state === 'offline' ?
      timestamp(receivedAt) : timestamp(event.event_time_utc);
    ordering = (time + 100_000_000_000_000_000_000n).toString().padStart(21, '0');
    for (const field of ['state', 'backlog_blocks', 'disk_free_bytes', 'agent_version']) payload[field] = event[field];
  }
  const { ta_topic, ta_received_ms, ...original } = event;
  check(Buffer.byteLength(JSON.stringify(original)) <= 5120, 'MQTT_SIZE');
  return { pk: 'MACHINE#' + payload.machine_id, sk: 'EVENT#' + payload.event_id,
    kind, payload, received_at_utc: receivedAt, ...(ordering === undefined ? {} : { ordering }) };
}

function makeTelemetryHandler({ events, now = Date.now, log = console }) {
  return async event => {
    let item;
    try {
      item = normalize(event, now);
    } catch (error) {
      if (!(error instanceof InvalidData)) throw error;
      log.warn({ code: error.message });
      return { accepted: false, reason: error.message };
    }
    const saved = await events.insertOrGet(item);
    if (saved.kind !== item.kind || !require('node:util').isDeepStrictEqual(saved.payload, item.payload)) {
      log.warn({ code: 'EVENT_ID_CONFLICT' });
      return { accepted: false, reason: 'EVENT_ID_CONFLICT' };
    }
    if (saved.kind === 'status') await events.applyStatus(saved);
    return { accepted: true };
  };
}

exports.makeTelemetryHandler = makeTelemetryHandler;
exports.handler = async event => require('./aws').telemetryHandler()(event);

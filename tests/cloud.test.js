'use strict';

const { readFileSync } = require('node:fs');
const { join } = require('node:path');
const { test } = require('node:test');
const assert = require('node:assert/strict');
const { makeRawHandler } = require('../cloud/raw');
const { makeTelemetryHandler } = require('../cloud/telemetry');
const { sha256 } = require('../cloud/validation');

const fixture = name => readFileSync(join(__dirname, 'fixtures', name));
const raw = fixture('block.csv');
const manifest = JSON.parse(fixture('manifest.json'));
const bucket = 'test-bucket';
const manifestKey = 'manifests/v1/cnc-01/exp-001/sync-01/0.json';
const log = { warn() {} };
const noFailures = { batchItemFailures: [] };
const failed = id => ({ batchItemFailures: [{ itemIdentifier: id }] });

function sqs(messageId, key = manifestKey) {
  return { messageId, body: JSON.stringify({ Records: [{
    eventSource: 'aws:s3', eventName: 'ObjectCreated:Put',
    s3: { bucket: { name: bucket }, object: { key: encodeURIComponent(key), versionId: 'v1' } }
  }] }) };
}

function rawSetup() {
  const objects = new Map([[manifestKey, fixture('manifest.json')], [manifest.raw_key, raw]]);
  const state = new Map();
  let rawReads = 0;
  let failFinish = false;
  const handler = makeRawHandler({
    bucket, log,
    daqConfigs: { 'synthetic-v1': { sample_rate_hz: 1000, tolerance_ns: 0,
      channels: Object.keys(manifest.channel_units), acoustic_unit: 'V' } },
    async getObject(key, _limit, version) {
      if (key.startsWith('raw/')) rawReads++;
      else assert.equal(version, 'v1');
      if (!objects.has(key)) throw new Error('NoSuchKey');
      return objects.get(key);
    },
    blocks: {
      async claim({ sk, digest, token }) {
        const item = state.get(sk);
        if (item && item.digest !== digest) return 'BLOCK_CONFLICT';
        if (item && item.state !== 'PROCESSING') return 'done';
        if (item?.token) return 'LEASE_BUSY';
        state.set(sk, { digest, token, state: 'PROCESSING' });
        return 'acquired';
      },
      async finish(result) {
        assert.equal(state.get(result.sk).token, result.token);
        if (failFinish) {
          failFinish = false;
          throw new Error('Transient DynamoDB failure');
        }
        Object.assign(state.get(result.sk), result);
      },
      async release({ sk, token }) {
        if (state.get(sk).token === token) delete state.get(sk).token;
      }
    }
  });
  return { handler, objects, state, reads: () => rawReads, failFinish: () => { failFinish = true; } };
}

test('valid block completes once, including concurrent duplicate delivery', async () => {
  const s = rawSetup();
  const results = await Promise.all(['a', 'b'].map(id => s.handler({ Records: [sqs(id)] })));
  assert.ok(results.some(result => result.batchItemFailures.length === 0));
  assert.deepEqual(await s.handler({ Records: [sqs('retry')] }), noFailures);
  assert.equal(s.state.get(0).state, 'COMPLETE');
  assert.equal(s.reads(), 1);
});

for (const [reason, change] of [
  ['RAW_CHECKSUM', m => { m.raw_sha256 = '0'.repeat(64); }],
  ['RAW_SIZE', m => { m.raw_bytes++; }],
  ['RECORD_COUNT', m => { m.sample_count++; m.last_sample_seq++; }],
  ['TIMESTAMP', (m, objects) => {
    const invalid = Buffer.from(raw.toString().replace('2026-11-09', '2026-02-30'));
    objects.set(m.raw_key, invalid);
    m.raw_sha256 = sha256(invalid);
  }]
]) {
  test(reason + ' persists rejection and acknowledges delivery', async () => {
    const s = rawSetup();
    const m = { ...manifest };
    change(m, s.objects);
    s.objects.set(manifestKey, Buffer.from(JSON.stringify(m)));
    assert.deepEqual(await s.handler({ Records: [sqs('bad')] }), noFailures);
    assert.equal(s.state.get(0).state, 'REJECTED');
    assert.equal(s.state.get(0).reason, reason);
  });
}

test('missing manifest retries only its SQS message', async () => {
  const s = rawSetup();
  const missing = manifestKey.replace('/0.json', '/1.json');
  assert.deepEqual(await s.handler({ Records: [sqs('missing', missing), sqs('ok')] }), failed('missing'));
  assert.equal(s.state.get(0).state, 'COMPLETE');
});

test('missing raw and failed completion are both retryable', async () => {
  const s = rawSetup();
  s.objects.delete(manifest.raw_key);
  const event = { Records: [sqs('retry')] };
  assert.deepEqual(await s.handler(event), failed('retry'));
  s.objects.set(manifest.raw_key, raw);
  s.failFinish();
  assert.deepEqual(await s.handler(event), failed('retry'));
  assert.deepEqual(await s.handler(event), noFailures);
  assert.equal(s.state.get(0).state, 'COMPLETE');
});

test('blocks received out of order process independently', async () => {
  const s = rawSetup();
  const key = manifestKey.replace('/0.json', '/1.json');
  const m = { ...manifest, block_seq: 1, first_sample_seq: 2, last_sample_seq: 3,
    start_utc: '2026-11-09T01:00:00.002000000Z', end_utc: '2026-11-09T01:00:00.003000000Z',
    raw_key: manifest.raw_key.replace('/0.csv', '/1.csv') };
  const second = Buffer.from(raw.toString().replace(/\n0,/g, '\n2,').replace(/\n1,/g, '\n3,')
    .replace('.000000000Z', '.002000000Z').replace('.001000000Z', '.003000000Z'));
  m.raw_sha256 = sha256(second);
  m.raw_bytes = second.length;
  s.objects.set(key, Buffer.from(JSON.stringify(m)));
  s.objects.set(m.raw_key, second);
  assert.deepEqual(await s.handler({ Records: [sqs('later', key), sqs('earlier')] }), noFailures);
  assert.deepEqual([...s.state.values()].map(item => item.state), ['COMPLETE', 'COMPLETE']);
});

const telemetry = { ta_topic: 'thinkalpha/cnc-01/telemetry', schema_version: 1, machine_id: 'cnc-01',
  event_id: 't-0001', event_time_utc: '2026-11-09T01:00:01Z', experiment_id: 'exp-001',
  stream_id: 'sync-01', block_seq: 0, window_start_utc: '2026-11-09T01:00:00Z',
  window_end_utc: '2026-11-09T01:00:01Z', feature_config_id: 'baseline-v1',
  features: { Fx_rms: 12.75 }, quality_flags: [] };
const status = { ta_topic: 'thinkalpha/cnc-01/status', schema_version: 1, machine_id: 'cnc-01',
  event_id: 's-0001', event_time_utc: '2026-11-09T01:00:01.000000001Z',
  state: 'online', backlog_blocks: 0, disk_free_bytes: 50000, agent_version: '0.1.0' };

test('telemetry deduplicates and rejects malformed or conflicting input', async () => {
  const saved = new Map();
  const handler = makeTelemetryHandler({ log, events: { async insertOrGet(item) {
    if (!saved.has(item.sk)) saved.set(item.sk, item);
    return saved.get(item.sk);
  } } });
  assert.deepEqual(await handler(telemetry), { accepted: true });
  assert.deepEqual(await handler(telemetry), { accepted: true });
  assert.equal((await handler({ ...telemetry, machine_id: 'other' })).reason, 'MQTT_TOPIC');
  assert.equal((await handler({ ...telemetry, event_time_utc: '2026-02-30T01:00:00Z' })).reason, 'TIMESTAMP');
  assert.equal((await handler({ ...telemetry, features: { Fx_rms: 50 } })).reason, 'EVENT_ID_CONFLICT');
  assert.equal(saved.size, 1);
});

test('status survives a retry after event insert and ignores older heartbeats', async () => {
  const history = new Map();
  let current;
  let fail = true;
  const handler = makeTelemetryHandler({ log, events: {
    async insertOrGet(item) {
      if (!history.has(item.sk)) history.set(item.sk, item);
      return history.get(item.sk);
    },
    async applyStatus(item) {
      if (fail) {
        fail = false;
        throw new Error('temporary');
      }
      if (!current || current.ordering < item.ordering) current = item;
    }
  } });
  await assert.rejects(handler(status), /temporary/);
  await handler(status);
  await handler({ ...status, event_id: 's-older', event_time_utc: '2026-11-09T01:00:01Z' });
  assert.equal(current.payload.event_id, 's-0001');
  const offline = { ...status, event_id: 's-lwt', state: 'offline', event_time_utc: null,
    ta_received_ms: Date.parse('2026-11-09T01:01:00Z') };
  await handler(offline);
  await handler({ ...offline, ta_received_ms: offline.ta_received_ms + 60000 });
  assert.equal(current.payload.state, 'offline');
  assert.equal(current.received_at_utc, '2026-11-09T01:01:00.000Z');
});

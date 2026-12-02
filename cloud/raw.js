'use strict';

const { randomUUID } = require('node:crypto');
const { InvalidData, check, json, sha256 } = require('./validation');
const { MAX_RAW, MAX_MANIFEST, validateManifest, validateCsv } = require('./raw-validation');

function makeRawHandler({ bucket, getObject, blocks, daqConfigs, now = Date.now, log = console }) {
  async function processNotification(record) {
    const source = record.s3?.bucket?.name;
    check(record.eventSource === 'aws:s3' && record.eventName?.startsWith('ObjectCreated:') &&
      source === bucket, 'S3_EVENT');
    const key = decodeURIComponent(record.s3.object.key.replace(/\+/g, ' '));
    check(/^manifests\/v1\/[a-z0-9-]+\/[a-z0-9-]+\/[a-z0-9-]+\/(0|[1-9]\d*)\.json$/.test(key),
      'MANIFEST_KEY');
    const bytes = await getObject(key, MAX_MANIFEST, record.s3.object.versionId);
    const manifest = json(bytes);
    const config = validateManifest(manifest, key, daqConfigs);
    const pk = [manifest.machine_id, manifest.experiment_id, manifest.stream_id].join('#');
    const sk = manifest.block_seq;
    const digest = sha256(bytes);
    const token = randomUUID();
    const outcome = await blocks.claim({ pk, sk, digest, token, now: now() });
    if (outcome === 'done') return;
    if (outcome !== 'acquired') throw new Error(outcome);
    try {
      let result = { state: 'COMPLETE' };
      try {
        const raw = await getObject(manifest.raw_key, MAX_RAW);
        validateCsv(raw, manifest, config);
      } catch (error) {
        if (!(error instanceof InvalidData)) throw error;
        result = { state: 'REJECTED', reason: error.message };
      }
      await blocks.finish({ pk, sk, token, manifest, ...result });
      if (result.reason) log.warn({ code: result.reason, key });
    } catch (error) {
      try {
        await blocks.release({ pk, sk, token });
      } catch (releaseError) {
        log.warn({ code: 'LEASE_RELEASE_FAILED', error: releaseError.name });
      }
      throw error;
    }
  }

  return async event => {
    const batchItemFailures = [];
    for (const message of event.Records) {
      try {
        const body = json(Buffer.from(message.body));
        if (body?.Event === 's3:TestEvent' && body.Bucket === bucket) continue;
        check(Array.isArray(body?.Records) && body.Records.length > 0, 'SQS_BODY');
        for (const record of body.Records) await processNotification(record);
      } catch (error) {
        log.warn({ messageId: message.messageId, code: error.message });
        batchItemFailures.push({ itemIdentifier: message.messageId });
      }
    }
    return { batchItemFailures };
  };
}

exports.makeRawHandler = makeRawHandler;
exports.handler = async event => require('./aws').rawHandler()(event);

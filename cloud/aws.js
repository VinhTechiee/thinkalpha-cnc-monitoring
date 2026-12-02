'use strict';

const { S3Client, GetObjectCommand } = require('@aws-sdk/client-s3');
const { DynamoDBClient } = require('@aws-sdk/client-dynamodb');
const { DynamoDBDocumentClient, GetCommand, PutCommand, UpdateCommand } = require('@aws-sdk/lib-dynamodb');
const { InvalidData } = require('./validation');
const { makeRawHandler } = require('./raw');
const { makeTelemetryHandler } = require('./telemetry');

const db = DynamoDBDocumentClient.from(new DynamoDBClient({}));
const s3 = new S3Client({});
const conditional = error => error.name === 'ConditionalCheckFailedException';

async function getItem(TableName, Key) {
  return (await db.send(new GetCommand({ TableName, Key, ConsistentRead: true }))).Item;
}

function blockStore(TableName) {
  return {
    async claim({ pk, sk, token, digest, now }) {
      const Key = { pk, sk };
      try {
        await db.send(new UpdateCommand({
          TableName, Key,
          ConditionExpression: 'attribute_not_exists(pk) OR (digest = :digest AND #s = :working AND lease_until <= :now)',
          UpdateExpression: 'SET digest = :digest, #s = :working, lease_until = :until, lease_token = :token',
          ExpressionAttributeNames: { '#s': 'state' },
          ExpressionAttributeValues: { ':digest': digest, ':working': 'PROCESSING',
            ':now': now, ':until': now + 65_000, ':token': token }
        }));
        return 'acquired';
      } catch (error) {
        if (!conditional(error)) throw error;
        const item = await getItem(TableName, Key);
        if (!item) return 'LEASE_BUSY';
        if (item.digest !== digest) return 'BLOCK_CONFLICT';
        return ['COMPLETE', 'REJECTED'].includes(item.state) ? 'done' : 'LEASE_BUSY';
      }
    },
    async finish({ pk, sk, token, state, manifest, reason }) {
      const values = { ':token': token, ':state': state, ':manifest': manifest };
      if (reason) values[':reason'] = reason;
      await db.send(new UpdateCommand({
        TableName, Key: { pk, sk }, ConditionExpression: 'lease_token = :token',
        UpdateExpression: 'SET #s = :state, manifest = :manifest' +
          (reason ? ', reason = :reason' : '') + ' REMOVE lease_token, lease_until',
        ExpressionAttributeNames: { '#s': 'state' }, ExpressionAttributeValues: values
      }));
    },
    async release({ pk, sk, token }) {
      try {
        await db.send(new UpdateCommand({
          TableName, Key: { pk, sk }, ConditionExpression: 'lease_token = :token',
          UpdateExpression: 'SET lease_until = :expired REMOVE lease_token',
          ExpressionAttributeValues: { ':token': token, ':expired': 0 }
        }));
      } catch (error) {
        if (!conditional(error)) throw error;
      }
    }
  };
}

function eventStore(TableName, statusTable) {
  return {
    async insertOrGet(Item) {
      try {
        await db.send(new PutCommand({ TableName, Item, ConditionExpression: 'attribute_not_exists(pk)' }));
        return Item;
      } catch (error) {
        if (!conditional(error)) throw error;
        const saved = await getItem(TableName, { pk: Item.pk, sk: Item.sk });
        if (!saved) throw error;
        return saved;
      }
    },
    async applyStatus(item) {
      try {
        await db.send(new PutCommand({
          TableName: statusTable,
          Item: { ...item, sk: 'STATUS' },
          ConditionExpression: 'attribute_not_exists(#o) OR #o < :order',
          ExpressionAttributeNames: { '#o': 'ordering' },
          ExpressionAttributeValues: { ':order': item.ordering }
        }));
      } catch (error) {
        if (!conditional(error)) throw error;
      }
    }
  };
}

async function readObject(Bucket, Key, maxBytes, VersionId) {
  const { Body, ContentLength } = await s3.send(new GetObjectCommand({ Bucket, Key, VersionId }));
  if (ContentLength > maxBytes) {
    Body.destroy();
    throw new InvalidData('OBJECT_TOO_LARGE');
  }
  const chunks = [];
  let size = 0;
  for await (const chunk of Body) {
    size += chunk.length;
    if (size > maxBytes) throw new InvalidData('OBJECT_TOO_LARGE');
    chunks.push(chunk);
  }
  if (size !== ContentLength) throw new Error('INCOMPLETE_S3_READ');
  return Buffer.concat(chunks, size);
}

let raw;
let telemetry;
exports.rawHandler = () => raw ??= makeRawHandler({
  bucket: process.env.DATA_BUCKET,
  getObject: (key, limit, version) => readObject(process.env.DATA_BUCKET, key, limit, version),
  blocks: blockStore(process.env.BLOCK_TABLE),
  daqConfigs: JSON.parse(process.env.DAQ_CONFIGS)
});
exports.telemetryHandler = () => telemetry ??= makeTelemetryHandler({
  events: eventStore(process.env.EVENT_TABLE, process.env.METADATA_TABLE)
});

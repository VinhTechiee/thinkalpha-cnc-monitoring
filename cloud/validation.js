'use strict';

const { createHash } = require('node:crypto');

class InvalidData extends Error {}
function check(condition, code) {
  if (!condition) throw new InvalidData(code);
}
const object = value => value !== null && typeof value === 'object' && !Array.isArray(value);
const id = value => typeof value === 'string' && /^[a-z0-9-]{1,64}$/.test(value);
const uint = value => Number.isSafeInteger(value) && value >= 0;
const number = value => typeof value === 'number' && Number.isFinite(value);
const sha256 = bytes => createHash('sha256').update(bytes).digest('hex');

function timestamp(value, exact = false) {
  const parts = typeof value === 'string' &&
    /^(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)(?:\.(\d{1,9}))?Z$/.exec(value);
  check(parts && (!exact || parts[2]?.length === 9), 'TIMESTAMP');
  const millis = Date.parse(parts[1] + 'Z');
  check(Number.isFinite(millis) && new Date(millis).toISOString().slice(0, 19) === parts[1], 'TIMESTAMP');
  return BigInt(millis) * 1_000_000n + BigInt((parts[2] || '').padEnd(9, '0'));
}

function json(bytes) {
  try {
    return JSON.parse(new TextDecoder('utf-8', { fatal: true, ignoreBOM: true }).decode(bytes));
  } catch {
    throw new InvalidData('INVALID_JSON');
  }
}

module.exports = { InvalidData, check, object, id, uint, number, sha256, timestamp, json };

'use strict';

const BOT_REPLY_PREFIXES = [
  '✅',
  '⚠️',
  '❌',
  '*ANUL',
  '*FORMULARIO',
  '*SOLICITUD',
  '*ERROR',
  'ERROR PROCESANDO',
  'ANULACIÓN',
  'ANULACION',
];

function isLikelyBotReply(text) {
  const trimmed = String(text || '').trim();
  if (!trimmed) return true;
  const upper = trimmed.toUpperCase();
  return BOT_REPLY_PREFIXES.some((prefix) => upper.startsWith(prefix));
}

class PendingPhotoBuffer {
  constructor({ windowMs = 6000, afterTextMs = 1500, maxWaitMs = 12000, onFlush } = {}) {
    if (typeof onFlush !== 'function') {
      throw new Error('PendingPhotoBuffer requiere un callback onFlush.');
    }
    this.windowMs = Math.max(0, Number(windowMs) || 0);
    this.afterTextMs = Math.max(10, Number(afterTextMs) || 1500);
    this.maxWaitMs = Math.max(this.windowMs, Number(maxWaitMs) || 12000);
    this.onFlush = onFlush;
    this.buckets = new Map();
  }

  setWindowMs(ms) {
    this.windowMs = Math.max(0, Number(ms) || 0);
    this.maxWaitMs = Math.max(this.windowMs, 12000);
  }

  _scheduleFlush(key, bucket, desiredDelayMs) {
    if (bucket.timer) {
      clearTimeout(bucket.timer);
      bucket.timer = null;
    }
    const elapsed = Date.now() - bucket.firstAt;
    const remaining = Math.max(0, this.maxWaitMs - elapsed);
    const delay = Math.min(Math.max(0, desiredDelayMs), remaining);
    bucket.timer = setTimeout(() => {
      this.flushKey(key);
    }, delay);
  }

  addPhoto(key, payload) {
    const entry = { ...payload, extraTexts: [] };
    if (this.windowMs <= 0) {
      this.onFlush(entry);
      return false;
    }

    let bucket = this.buckets.get(key);
    if (!bucket) {
      bucket = {
        entries: [],
        firstAt: Date.now(),
        timer: null,
      };
      this.buckets.set(key, bucket);
    }
    bucket.entries.push(entry);
    this._scheduleFlush(key, bucket, this.windowMs);
    return true;
  }

  attachText(key, text) {
    const clean = String(text || '').trim();
    if (!clean || isLikelyBotReply(clean)) {
      return false;
    }
    const bucket = this.buckets.get(key);
    if (!bucket || bucket.entries.length === 0) {
      return false;
    }
    for (const entry of bucket.entries) {
      entry.extraTexts.push(clean);
    }
    this._scheduleFlush(key, bucket, this.afterTextMs);
    return true;
  }

  flushKey(key) {
    const bucket = this.buckets.get(key);
    if (!bucket) return [];
    if (bucket.timer) {
      clearTimeout(bucket.timer);
      bucket.timer = null;
    }
    this.buckets.delete(key);
    for (const entry of bucket.entries) {
      this.onFlush(entry);
    }
    return bucket.entries;
  }

  flushAll() {
    for (const key of Array.from(this.buckets.keys())) {
      this.flushKey(key);
    }
  }

  clearAll() {
    for (const bucket of this.buckets.values()) {
      if (bucket.timer) {
        clearTimeout(bucket.timer);
      }
    }
    this.buckets.clear();
  }

  pendingCount() {
    let count = 0;
    for (const bucket of this.buckets.values()) {
      count += bucket.entries.length;
    }
    return count;
  }
}

module.exports = {
  PendingPhotoBuffer,
  isLikelyBotReply,
};

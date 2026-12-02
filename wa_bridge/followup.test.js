'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const { PendingPhotoBuffer, isLikelyBotReply } = require('./followup');

function wait(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

test('isLikelyBotReply detects bot status prefixes and empty text', () => {
  assert.equal(isLikelyBotReply(''), true);
  assert.equal(isLikelyBotReply('✅ *ANULADO*\n• Código: 123'), true);
  assert.equal(isLikelyBotReply('⚠️ *SOLICITUD EN REVISIÓN MANUAL*'), true);
  assert.equal(isLikelyBotReply('❌ *FORMULARIO NO ANULABLE*'), true);
  assert.equal(isLikelyBotReply('ERROR PROCESANDO SOLICITUD'), true);
  assert.equal(isLikelyBotReply('error de rollo'), false);
  assert.equal(isLikelyBotReply('no imprimió la serie'), false);
});

test('PendingPhotoBuffer merges follow-up text from same sender before flushing', async () => {
  const flushed = [];
  const buf = new PendingPhotoBuffer({
    windowMs: 120,
    afterTextMs: 40,
    maxWaitMs: 300,
    onFlush: (entry) => flushed.push(entry),
  });

  const buffered = buf.addPhoto('g1::user1', { id: 'img1' });
  assert.equal(buffered, true);
  assert.equal(buf.pendingCount(), 1);

  await wait(20);
  assert.equal(buf.attachText('g1::user1', 'se acabo el rollo'), true);
  assert.equal(buf.attachText('g1::user1', 'punto 27'), true);

  await wait(120);
  assert.equal(flushed.length, 1);
  assert.equal(flushed[0].id, 'img1');
  assert.deepEqual(flushed[0].extraTexts, ['se acabo el rollo', 'punto 27']);
  assert.equal(buf.pendingCount(), 0);
});

test('PendingPhotoBuffer attaches single follow-up text to consecutive photos from same sender and ignores other senders', async () => {
  const flushed = [];
  const buf = new PendingPhotoBuffer({
    windowMs: 150,
    afterTextMs: 40,
    maxWaitMs: 400,
    onFlush: (entry) => flushed.push(entry),
  });

  buf.addPhoto('g1::user1', { id: 'p1' });
  buf.addPhoto('g1::user1', { id: 'p2' });
  assert.equal(buf.attachText('g1::user2', 'otro remitente'), false);
  assert.equal(buf.attachText('g1::user1', 'quincenazo'), true);

  await wait(120);
  assert.equal(flushed.length, 2);
  assert.equal(flushed[0].id, 'p1');
  assert.deepEqual(flushed[0].extraTexts, ['quincenazo']);
  assert.equal(flushed[1].id, 'p2');
  assert.deepEqual(flushed[1].extraTexts, ['quincenazo']);
});

test('PendingPhotoBuffer flushes immediately when windowMs is 0', () => {
  const flushed = [];
  const buf = new PendingPhotoBuffer({
    windowMs: 0,
    onFlush: (entry) => flushed.push(entry),
  });

  const buffered = buf.addPhoto('g1::user1', { id: 'instant' });
  assert.equal(buffered, false);
  assert.equal(flushed.length, 1);
  assert.equal(flushed[0].id, 'instant');
  assert.deepEqual(flushed[0].extraTexts, []);
});

test('PendingPhotoBuffer setWindowMs updates delay behavior dynamically', () => {
  const flushed = [];
  const buf = new PendingPhotoBuffer({
    windowMs: 500,
    onFlush: (entry) => flushed.push(entry),
  });

  buf.setWindowMs(0);
  const buffered = buf.addPhoto('g1::user1', { id: 'after-disable' });
  assert.equal(buffered, false);
  assert.equal(flushed.length, 1);
  assert.equal(flushed[0].id, 'after-disable');
});

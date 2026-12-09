'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const { ConnectionWatchdog, isRecoverableDisconnect } = require('./watchdog');

function wait(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

test('armAuthenticated triggers restart after timeout and clears web cache from 2nd attempt', async () => {
  const events = [];
  const watchdog = new ConnectionWatchdog({
    startTimeoutMs: 200,
    authReadyTimeoutMs: 60,
    baseReconnectDelayMs: 20,
    onTriggerRestart: (ev) => events.push(ev),
  });

  watchdog.armAuthenticated();
  await wait(95);
  assert.deepEqual(events, [
    { reason: 'authenticated_timeout', attempt: 1, clearWebCache: false },
  ]);

  watchdog.armAuthenticated();
  await wait(95);
  assert.deepEqual(events, [
    { reason: 'authenticated_timeout', attempt: 1, clearWebCache: false },
    { reason: 'authenticated_timeout', attempt: 2, clearWebCache: true },
  ]);
});

test('markReady cancels authenticated timer and resets failure counter', async () => {
  const events = [];
  const watchdog = new ConnectionWatchdog({
    startTimeoutMs: 200,
    authReadyTimeoutMs: 60,
    baseReconnectDelayMs: 20,
    onTriggerRestart: (ev) => events.push(ev),
  });

  watchdog.armAuthenticated();
  await wait(95);
  assert.equal(events.length, 1);

  watchdog.armAuthenticated();
  await wait(20);
  watchdog.markReady();
  await wait(70);
  assert.equal(events.length, 1);
  assert.equal(watchdog.consecutiveFailures, 0);
});

test('markQr cancels starting timer so QR scanning is never interrupted', async () => {
  const events = [];
  const watchdog = new ConnectionWatchdog({
    startTimeoutMs: 60,
    authReadyTimeoutMs: 60,
    baseReconnectDelayMs: 20,
    onTriggerRestart: (ev) => events.push(ev),
  });

  watchdog.armStarting();
  await wait(20);
  watchdog.markQr();
  await wait(75);
  assert.equal(events.length, 0);
});

test('scheduleReconnect uses exponential backoff for NAVIGATION and skips LOGOUT', async () => {
  const events = [];
  const watchdog = new ConnectionWatchdog({
    startTimeoutMs: 200,
    authReadyTimeoutMs: 200,
    baseReconnectDelayMs: 15,
    maxReconnectDelayMs: 100,
    onTriggerRestart: (ev) => events.push(ev),
  });

  assert.equal(isRecoverableDisconnect('LOGOUT'), false);
  assert.equal(isRecoverableDisconnect('NAVIGATION'), true);
  assert.equal(watchdog.scheduleReconnect('LOGOUT'), false);

  const d1 = watchdog.scheduleReconnect('NAVIGATION');
  assert.equal(d1, 15);
  await wait(35);

  const d2 = watchdog.scheduleReconnect('NAVIGATION');
  assert.equal(d2, 30);
  await wait(50);

  const d3 = watchdog.scheduleReconnect('NAVIGATION');
  assert.equal(d3, 60);
  await wait(80);

  assert.equal(events.length, 3);
  assert.equal(events[0].attempt, 1);
  assert.equal(events[1].attempt, 2);
  assert.equal(events[2].attempt, 3);
});

test('cancel stops any pending timer cleanly', async () => {
  const events = [];
  const watchdog = new ConnectionWatchdog({
    startTimeoutMs: 60,
    authReadyTimeoutMs: 60,
    baseReconnectDelayMs: 20,
    onTriggerRestart: (ev) => events.push(ev),
  });

  watchdog.armStarting();
  watchdog.cancel();
  await wait(85);
  assert.equal(events.length, 0);
});

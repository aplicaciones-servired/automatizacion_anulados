'use strict';

const NON_RECOVERABLE_DISCONNECT_REASONS = new Set(['LOGOUT']);

/**
 * Determina si una desconexión de WhatsApp Web admite reconexión automática.
 */
function isRecoverableDisconnect(reason) {
  const norm = String(reason || '').trim().toUpperCase();
  if (!norm) return true;
  return !NON_RECOVERABLE_DISCONNECT_REASONS.has(norm);
}

/**
 * Watchdog de conexión para evitar bloqueos silenciosos en `starting`, `authenticated` o caídas de red.
 */
class ConnectionWatchdog {
  constructor({
    startTimeoutMs = 120_000,
    authReadyTimeoutMs = 90_000,
    baseReconnectDelayMs = 15_000,
    maxReconnectDelayMs = 300_000,
    onTriggerRestart,
  } = {}) {
    if (typeof onTriggerRestart !== 'function') {
      throw new Error('ConnectionWatchdog requiere un callback onTriggerRestart.');
    }
    this.startTimeoutMs = Math.max(50, Number(startTimeoutMs) || 120_000);
    this.authReadyTimeoutMs = Math.max(50, Number(authReadyTimeoutMs) || 90_000);
    this.baseReconnectDelayMs = Math.max(10, Number(baseReconnectDelayMs) || 15_000);
    this.maxReconnectDelayMs = Math.max(
      this.baseReconnectDelayMs,
      Number(maxReconnectDelayMs) || 300_000
    );
    this.onTriggerRestart = onTriggerRestart;
    this.timer = null;
    this.consecutiveFailures = 0;
  }

  _arm(delayMs, reason) {
    this.cancel();
    this.timer = setTimeout(() => {
      this.timer = null;
      this.consecutiveFailures += 1;
      const attempt = this.consecutiveFailures;
      this.onTriggerRestart({
        reason,
        attempt,
        clearWebCache: attempt >= 2,
      });
    }, delayMs);
  }

  armStarting() {
    this._arm(this.startTimeoutMs, 'starting_timeout');
  }

  armAuthenticated() {
    this._arm(this.authReadyTimeoutMs, 'authenticated_timeout');
  }

  scheduleReconnect(reason = 'disconnected') {
    if (!isRecoverableDisconnect(reason)) {
      this.cancel();
      return false;
    }
    const exponent = Math.min(this.consecutiveFailures, 6);
    const delayMs = Math.min(
      this.baseReconnectDelayMs * Math.pow(2, exponent),
      this.maxReconnectDelayMs
    );
    this._arm(delayMs, reason);
    return delayMs;
  }

  markQr() {
    this.cancel();
  }

  markReady() {
    this.cancel();
    this.consecutiveFailures = 0;
  }

  cancel() {
    if (this.timer) {
      clearTimeout(this.timer);
      this.timer = null;
    }
  }
}

module.exports = {
  ConnectionWatchdog,
  NON_RECOVERABLE_DISCONNECT_REASONS,
  isRecoverableDisconnect,
};

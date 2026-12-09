'use strict';

const fs = require('fs');
const path = require('path');
const readline = require('readline');
const { spawn } = require('child_process');
const qrcode = require('qrcode-terminal');
const { Client, LocalAuth } = require('whatsapp-web.js');
const { createDashboardServer } = require('./dashboard');
const { PendingPhotoBuffer, isLikelyBotReply } = require('./followup');
const { ConnectionWatchdog, isRecoverableDisconnect } = require('./watchdog');

const ROOT_DIR = path.resolve(__dirname, '..');

function cleanWwebjsWebCache(dirs) {
  let removed = 0;
  for (const baseDir of dirs) {
    if (!baseDir) continue;
    const cachePath = path.join(baseDir, '.wwebjs_cache');
    if (!fs.existsSync(cachePath)) continue;
    try {
      fs.rmSync(cachePath, { recursive: true, force: true });
      removed += 1;
    } catch {
      // ignore
    }
  }
  return removed;
}

function normalizeGroupName(name) {
  return String(name || '').trim().replace(/\s+/g, ' ').toLowerCase();
}

const CHROMIUM_LOCK_NAMES = new Set([
  'SingletonLock',
  'SingletonCookie',
  'SingletonSocket',
  'DevToolsActivePort',
]);

function cleanStaleChromiumLocks(rootDir, depth = 0, maxDepth = 3) {
  if (!rootDir || depth > maxDepth || !fs.existsSync(rootDir)) {
    return 0;
  }
  let removed = 0;
  let entries = [];
  try {
    entries = fs.readdirSync(rootDir, { withFileTypes: true });
  } catch {
    return 0;
  }

  for (const entry of entries) {
    const fullPath = path.join(rootDir, entry.name);
    if (CHROMIUM_LOCK_NAMES.has(entry.name)) {
      try {
        fs.unlinkSync(fullPath);
        removed += 1;
      } catch {
        try {
          fs.rmSync(fullPath, { force: true });
          removed += 1;
        } catch {
          // ignore
        }
      }
      continue;
    }
    if (entry.isDirectory() && depth < maxDepth) {
      removed += cleanStaleChromiumLocks(fullPath, depth + 1, maxDepth);
    }
  }
  return removed;
}

function detectChromeExecutable() {
  const candidates = [
    process.env.CHROME_PATH,
    '/usr/bin/chromium',
    '/usr/bin/chromium-browser',
    '/usr/bin/google-chrome',
    '/usr/bin/google-chrome-stable',
    'C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe',
    'C:\\Program Files (x86)\\Google\\Chrome\\Application\\chrome.exe',
    process.env.LOCALAPPDATA
      ? path.join(process.env.LOCALAPPDATA, 'Google', 'Chrome', 'Application', 'chrome.exe')
      : null,
  ].filter(Boolean);

  for (const candidate of candidates) {
    if (fs.existsSync(candidate)) {
      return candidate;
    }
  }
  return null;
}

function extensionFromMime(mimetype) {
  const mime = String(mimetype || '').toLowerCase();
  if (mime.includes('png')) return '.png';
  if (mime.includes('webp')) return '.webp';
  return '.jpg';
}

function getMessageDedupKeys(msg) {
  const keys = [];
  if (msg && msg.id) {
    if (msg.id.id) keys.push(String(msg.id.id));
    if (msg.id._serialized) keys.push(String(msg.id._serialized));
  }
  return keys;
}

function getPrimaryMessageId(msg) {
  if (msg && msg.id) {
    if (msg.id.id) return String(msg.id.id);
    if (msg.id._serialized) return String(msg.id._serialized);
  }
  return `wa_${Date.now()}`;
}

function sleep(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

async function downloadMediaWithRetry(msg, retries = 2, logWarnFn = console.error) {
  for (let attempt = 0; attempt <= retries; attempt += 1) {
    try {
      const media = await msg.downloadMedia();
      if (media && media.data) {
        return media;
      }
    } catch (err) {
      logWarnFn(`Intento ${attempt + 1} descargando media falló: ${err.message}`);
    }
    if (attempt < retries) {
      await sleep(1000);
    }
  }
  return null;
}

function inferLogLevel(line) {
  if (line.includes('[ERROR]') || line.includes('[CRITICAL]')) return 'ERROR';
  if (line.includes('[WARNING]') || line.includes('[WARN]')) return 'WARN';
  return 'INFO';
}

function startPythonWorker(onPythonLog) {
  const pythonBin = process.env.PYTHON_BIN || (process.platform === 'win32' ? 'python' : 'python3');
  const py = spawn(pythonBin, ['-u', '-m', 'src.transport.bridge_worker'], {
    cwd: ROOT_DIR,
    stdio: ['pipe', 'pipe', 'pipe'],
    env: {
      ...process.env,
      PYTHONUTF8: '1',
      PYTHONIOENCODING: 'utf-8',
    },
  });

  let nextId = 1;
  const pending = new Map();
  let readyResolved = false;
  let resolveReady;
  let rejectReady;

  const readyPromise = new Promise((resolve, reject) => {
    resolveReady = resolve;
    rejectReady = reject;
  });

  const rlOut = readline.createInterface({ input: py.stdout, crlfDelay: Infinity });
  const rlErr = readline.createInterface({ input: py.stderr, crlfDelay: Infinity });

  rlErr.on('line', (line) => {
    process.stderr.write(`${line}\n`);
    if (typeof onPythonLog === 'function' && line.trim()) {
      onPythonLog(inferLogLevel(line), line);
    }
  });

  rlOut.on('line', (line) => {
    const trimmed = line.trim();
    if (!trimmed) return;

    let msg;
    try {
      msg = JSON.parse(trimmed);
    } catch (err) {
      process.stderr.write(`[wa_bridge] [ERROR] Respuesta no-JSON desde bridge_worker: ${trimmed} (${err.message})\n`);
      return;
    }

    if (msg.type === 'ready' && !readyResolved) {
      readyResolved = true;
      resolveReady(msg.config);
      return;
    }

    if (msg.id !== undefined && msg.id !== null && pending.has(msg.id)) {
      const { resolve, reject } = pending.get(msg.id);
      pending.delete(msg.id);
      if (msg.type === 'error') {
        reject(new Error(msg.error || 'Error en bridge_worker'));
      } else {
        resolve(msg);
      }
      return;
    }

    if (msg.type === 'error') {
      process.stderr.write(`[wa_bridge] [ERROR] Error sin id en bridge_worker: ${msg.error}\n`);
    }
  });

  py.on('exit', (code, signal) => {
    const reason = new Error(`bridge_worker terminó (code=${code}, signal=${signal})`);
    if (!readyResolved) {
      readyResolved = true;
      rejectReady(reason);
    }
    for (const [, waiter] of pending.entries()) {
      waiter.reject(reason);
    }
    pending.clear();
  });

  py.on('error', (err) => {
    if (!readyResolved) {
      readyResolved = true;
      rejectReady(err);
    }
    for (const [, waiter] of pending.entries()) {
      waiter.reject(err);
    }
    pending.clear();
  });

  function sendCommand(payload) {
    return new Promise((resolve, reject) => {
      if (py.killed || !py.stdin.writable) {
        reject(new Error('bridge_worker stdin no disponible.'));
        return;
      }
      const id = nextId;
      nextId += 1;
      pending.set(id, { resolve, reject });
      py.stdin.write(`${JSON.stringify({ ...payload, id })}\n`, 'utf-8');
    });
  }

  return { py, readyPromise, sendCommand };
}

async function main() {
  let dashboard = null;
  const pythonEarlyLogs = [];

  function emitBridgeLog(level, msg) {
    console.error(`[wa_bridge] ${new Date().toISOString()} [${level}] ${msg}`);
    if (dashboard) {
      dashboard.pushLog(level, 'wa_bridge', msg);
    }
  }

  const logInfo = (msg) => emitBridgeLog('INFO', msg);
  const logWarn = (msg) => emitBridgeLog('WARN', msg);
  const logError = (msg) => emitBridgeLog('ERROR', msg);

  logInfo('Iniciando puente Python (src.transport.bridge_worker)...');
  const worker = startPythonWorker((level, line) => {
    if (dashboard) {
      dashboard.pushLog(level, 'python', line);
    } else {
      pythonEarlyLogs.push({ level, line });
    }
  });

  const config = await worker.readyPromise;

  const chromePath = detectChromeExecutable();
  if (!chromePath) {
    throw new Error(
      'No se encontró Google Chrome o Chromium. Define CHROME_PATH o instala Chromium/Chrome.'
    );
  }

  fs.mkdirSync(config.fotos_dir, { recursive: true });
  fs.mkdirSync(config.wwebjs_auth_dir, { recursive: true });

  const groupLookup = new Map();
  function rebuildGroupLookup() {
    groupLookup.clear();
    for (const [groupName, zona] of Object.entries(config.wa_groups || {})) {
      groupLookup.set(normalizeGroupName(groupName), {
        name: groupName.trim(),
        zona: String(zona),
      });
    }
  }
  rebuildGroupLookup();

  const seenIds = new Set();
  const fifoQueue = [];
  let queueRunning = false;
  let shuttingDown = false;
  let activeClient = null;
  let monitoredChatEntries = [];
  let clientGeneration = 0;
  let restartingPromise = null;

  const botState = {
    status: 'starting',
    qr_raw: '',
    qr_updated_at: null,
    paused: false,
    queue_length: 0,
    current_item: null,
    monitored_groups: [],
    last_error: '',
  };

  function syncQueueCount() {
    botState.queue_length = fifoQueue.length;
    if (dashboard) dashboard.notifyStatus();
  }

  function markSeen(msg) {
    const keys = getMessageDedupKeys(msg);
    for (const k of keys) {
      if (seenIds.has(k)) return false;
    }
    for (const k of keys) {
      seenIds.add(k);
    }
    if (seenIds.size > 5000) {
      const firstKey = seenIds.values().next().value;
      seenIds.delete(firstKey);
    }
    return true;
  }

  async function resolveSenderName(msg) {
    try {
      const contact = await msg.getContact();
      return (
        contact.pushname ||
        contact.name ||
        contact.number ||
        msg.author ||
        'Desconocido'
      );
    } catch {
      return msg.author || 'Desconocido';
    }
  }

  async function processQueueItem(item) {
    const { msg, chat, groupInfo, extraTexts = [] } = item;
    const waMessageId = getPrimaryMessageId(msg);

    const statusResp = await worker.sendCommand({
      cmd: 'is_processed',
      wa_message_id: waMessageId,
    });
    if (statusResp.processed) {
      logInfo(`Mensaje ${waMessageId} ya estaba registrado en SQLite; omitiendo.`);
      return;
    }

    const media = await downloadMediaWithRetry(msg, 2, logWarn);
    if (!media) {
      logWarn(`No se pudo descargar media para msg=${waMessageId} en '${chat.name}'.`);
      return;
    }

    const ext = extensionFromMime(media.mimetype);
    const safeId = waMessageId.replace(/[^a-zA-Z0-9_-]/g, '_');
    const fotoPath = path.join(config.fotos_dir, `${Date.now()}_${safeId}${ext}`);
    fs.writeFileSync(fotoPath, Buffer.from(media.data, 'base64'));

    const remitente = await resolveSenderName(msg);
    const textParts = [];
    if (msg.body && String(msg.body).trim()) {
      textParts.push(String(msg.body).trim());
    }
    for (const extra of extraTexts) {
      if (extra && String(extra).trim()) {
        textParts.push(String(extra).trim());
      }
    }
    const textoMensaje = textParts.join('\n');
    if (extraTexts.length > 0) {
      logInfo(
        `Texto aclaratorio adjuntado (${extraTexts.length} mensaje(s)) a msg=${waMessageId}: '${textoMensaje.slice(0, 120)}'`
      );
    }
    botState.current_item = {
      grupo: chat.name || groupInfo.name,
      zona: groupInfo.zona,
      remitente,
      wa_message_id: waMessageId,
    };
    if (dashboard) dashboard.notifyStatus();

    logInfo(
      `Procesando foto en '${chat.name}' (zona ${groupInfo.zona}) de '${remitente}' msg=${waMessageId}`
    );

    const result = await worker.sendCommand({
      cmd: 'process_photo',
      zona: groupInfo.zona,
      grupo: chat.name || groupInfo.name,
      remitente,
      texto_mensaje: textoMensaje,
      foto_path: fotoPath,
      wa_message_id: waMessageId,
      persist: true,
    });

    if (dashboard) {
      dashboard.notifyRecordProcessed({
        wa_message_id: waMessageId,
        grupo: chat.name || groupInfo.name,
        outcomes: result.outcomes || [],
      });
    }

    const canReply = !config.dry_run || config.wa_reply_in_dry_run;
    if (result.reply_text && canReply) {
      try {
        await msg.reply(result.reply_text);
        logInfo(`Respuesta con cita enviada en '${chat.name}' para msg=${waMessageId}.`);
      } catch (err) {
        logWarn(`Fallo msg.reply para msg=${waMessageId} (${err.message}); enviando mensaje directo.`);
        try {
          await chat.sendMessage(result.reply_text);
        } catch (sendErr) {
          logError(`No se pudo enviar respuesta directa para msg=${waMessageId}: ${sendErr.message}`);
        }
      }
    }

    const rawTargets =
      Array.isArray(result.alert_phones) && result.alert_phones.length > 0
        ? result.alert_phones
        : String(result.alert_phone || config.wa_alert_phone || '').split(/[,;\r\n]+/);
    const targetPhones = [];
    const seenAlertPhones = new Set();
    for (const rawPhone of rawTargets) {
      const cleanPhone = String(rawPhone || '').replace(/\D/g, '');
      if (cleanPhone && !seenAlertPhones.has(cleanPhone)) {
        seenAlertPhones.add(cleanPhone);
        targetPhones.push(cleanPhone);
      }
    }
    if (result.alert_text && targetPhones.length > 0 && activeClient) {
      const routeInfo = result.alert_route ? ` (${result.alert_route})` : '';
      for (const cleanPhone of targetPhones) {
        const alertJid = `${cleanPhone}@c.us`;
        try {
          await activeClient.sendMessage(alertJid, result.alert_text);
          logInfo(`Alerta privada enviada a ${cleanPhone}${routeInfo} para msg=${waMessageId}.`);
        } catch (alertErr) {
          logError(`Error enviando alerta privada a ${cleanPhone}: ${alertErr.message}`);
        }
      }
    }
  }

  async function drainQueue() {
    if (queueRunning || botState.paused) return;
    queueRunning = true;
    try {
      while (fifoQueue.length > 0 && !shuttingDown && !botState.paused) {
        const item = fifoQueue.shift();
        syncQueueCount();
        try {
          await processQueueItem(item);
        } catch (err) {
          logError(`Error procesando item en cola FIFO: ${err.message}`);
        } finally {
          botState.current_item = null;
          syncQueueCount();
        }
      }
    } finally {
      queueRunning = false;
      botState.current_item = null;
      syncQueueCount();
    }
  }

  const followupWindowMs = Math.max(0, Number(config.wa_followup_text_seconds ?? 6)) * 1000;
  const followupBuffer = new PendingPhotoBuffer({
    windowMs: followupWindowMs,
    onFlush: (entry) => {
      enqueueMessage(entry.msg, entry.chat, entry.groupInfo, entry.extraTexts);
    },
  });

  function enqueueMessage(msg, chat, groupInfo, extraTexts = []) {
    if (!markSeen(msg)) return false;
    fifoQueue.push({
      msg,
      chat,
      groupInfo,
      extraTexts: Array.isArray(extraTexts) ? extraTexts : [],
    });
    logInfo(`Foto encolada (${fifoQueue.length} en espera) de '${chat.name}' msg=${getPrimaryMessageId(msg)}.`);
    syncQueueCount();
    if (!botState.paused) {
      void drainQueue();
    }
    return true;
  }

  async function sendGroupReply({ grupo, zona, replyText, originalWaMessageId }) {
    if (!replyText) {
      return { sent: false, reason: 'Sin texto de respuesta.' };
    }
    if (config.dry_run && !config.wa_reply_in_dry_run) {
      return { sent: false, reason: 'DRY_RUN activo sin respuestas en WhatsApp.' };
    }
    if (!activeClient || botState.status !== 'ready') {
      return { sent: false, reason: 'WhatsApp no está conectado.' };
    }

    const normGrupo = normalizeGroupName(grupo);
    let targetEntry =
      monitoredChatEntries.find((e) => normalizeGroupName(e.chat.name) === normGrupo) ||
      monitoredChatEntries.find((e) => String(e.groupInfo.zona) === String(zona));

    if (!targetEntry) {
      try {
        const chats = await activeClient.getChats();
        for (const c of chats) {
          if (!c.isGroup) continue;
          const gInfo = groupLookup.get(normalizeGroupName(c.name));
          if (
            (normGrupo && normalizeGroupName(c.name) === normGrupo) ||
            (gInfo && String(gInfo.zona) === String(zona))
          ) {
            targetEntry = { chat: c, groupInfo: gInfo || { name: c.name, zona: String(zona) } };
            break;
          }
        }
      } catch (err) {
        return { sent: false, reason: err.message };
      }
    }

    if (!targetEntry || !targetEntry.chat) {
      return { sent: false, reason: `Grupo no encontrado en WhatsApp (${grupo || zona}).` };
    }

    try {
      if (originalWaMessageId) {
        const recent = await targetEntry.chat.fetchMessages({ limit: 30 });
        const orig = recent.find((m) => getMessageDedupKeys(m).includes(String(originalWaMessageId)));
        if (orig) {
          await orig.reply(replyText);
          logInfo(`Respuesta con cita enviada tras gestión web en '${targetEntry.chat.name}'.`);
          return { sent: true, mode: 'reply' };
        }
      }
      await targetEntry.chat.sendMessage(replyText);
      logInfo(`Respuesta directa enviada tras gestión web en '${targetEntry.chat.name}'.`);
      return { sent: true, mode: 'direct' };
    } catch (err) {
      logWarn(`No se pudo enviar respuesta en WhatsApp tras gestión web: ${err.message}`);
      return { sent: false, reason: err.message };
    }
  }

  async function runCatchupOnChats(customLimit = null) {
    if (!activeClient || botState.status !== 'ready') {
      throw new Error('WhatsApp aún no está conectado.');
    }
    const limitOnStart = Number(
      customLimit !== null ? customLimit : config.wa_process_last_on_start || 0
    );
    if (limitOnStart <= 0) {
      return { checked: 0, queued: 0 };
    }

    if (monitoredChatEntries.length === 0) {
      const chats = await activeClient.getChats();
      monitoredChatEntries = [];
      for (const chat of chats) {
        if (!chat.isGroup) continue;
        const groupInfo = groupLookup.get(normalizeGroupName(chat.name));
        if (groupInfo) monitoredChatEntries.push({ chat, groupInfo });
      }
    }

    let totalChecked = 0;
    let totalQueued = 0;
    for (const { chat, groupInfo } of monitoredChatEntries) {
      const messages = await chat.fetchMessages({ limit: 15 });
      const imageMsgs = messages
        .filter((m) => m.hasMedia && m.type === 'image')
        .filter((m) => config.wa_process_own_photos || !m.fromMe)
        .sort((a, b) => (a.timestamp || 0) - (b.timestamp || 0))
        .slice(-limitOnStart);

      let queuedCount = 0;
      for (const m of imageMsgs) {
        const waMessageId = getPrimaryMessageId(m);
        const resp = await worker.sendCommand({
          cmd: 'is_processed',
          wa_message_id: waMessageId,
        });
        if (!resp.processed && enqueueMessage(m, chat, groupInfo)) {
          queuedCount += 1;
        }
      }
      totalChecked += imageMsgs.length;
      totalQueued += queuedCount;
      logInfo(
        `Catch-up en '${chat.name}': ${imageMsgs.length} últimas fotos revisadas, ${queuedCount} encoladas.`
      );
    }
    return { checked: totalChecked, queued: totalQueued };
  }

  const headless = process.env.WWEBJS_HEADLESS !== 'false';
  const startTimeoutMs = Math.max(15, Number(process.env.WA_START_TIMEOUT_SEC || 120)) * 1000;
  const authReadyTimeoutMs = Math.max(15, Number(process.env.WA_AUTH_READY_TIMEOUT_SEC || 90)) * 1000;
  const baseReconnectDelayMs = Math.max(5, Number(process.env.WA_RECONNECT_BASE_SEC || 15)) * 1000;

  const watchdog = new ConnectionWatchdog({
    startTimeoutMs,
    authReadyTimeoutMs,
    baseReconnectDelayMs,
    onTriggerRestart: ({ reason, attempt, clearWebCache }) => {
      if (shuttingDown) return;
      logWarn(
        `Auto-recuperación WhatsApp disparada (motivo=${reason}, intento=${attempt}${clearWebCache ? ', limpiando .wwebjs_cache' : ''})...`
      );
      if (clearWebCache) {
        const cleaned = cleanWwebjsWebCache([ROOT_DIR, __dirname]);
        if (cleaned > 0) {
          logInfo(`Caché web .wwebjs_cache limpiado (${cleaned} ruta(s)); sesión emparejada conservada.`);
        }
      }
      void restartWhatsAppClient(false).catch((err) => {
        logError(`Error en auto-recuperación de WhatsApp: ${err.message}`);
      });
    },
  });

  function createAndStartWhatsAppClient() {
    const gen = ++clientGeneration;
    let lastLoadingBucket = -1;
    botState.status = 'starting';
    botState.qr_raw = '';
    botState.last_error = '';
    botState.monitored_groups = [];
    monitoredChatEntries = [];
    if (dashboard) dashboard.notifyStatus();

    const cleanedLocks = cleanStaleChromiumLocks(config.wwebjs_auth_dir);
    if (cleanedLocks > 0) {
      logInfo(`Limpiados ${cleanedLocks} lock(s) previos de Chromium en ${config.wwebjs_auth_dir}.`);
    }

    const client = new Client({
      authStrategy: new LocalAuth({
        dataPath: config.wwebjs_auth_dir,
      }),
      puppeteer: {
        executablePath: chromePath,
        headless,
        args: [
          '--no-sandbox',
          '--disable-setuid-sandbox',
          '--disable-dev-shm-usage',
        ],
      },
    });
    activeClient = client;

    client.on('qr', (qr) => {
      if (gen !== clientGeneration || shuttingDown) return;
      watchdog.markQr();
      botState.status = 'qr';
      botState.qr_raw = qr;
      botState.qr_updated_at = new Date().toISOString();
      botState.last_error = '';
      if (dashboard) dashboard.notifyStatus();

      console.log('\nEscanea este código QR en WhatsApp > Dispositivos vinculados (o abre el panel web):');
      qrcode.generate(qr, { small: true });
    });

    client.on('loading_screen', (percent, message) => {
      if (gen !== clientGeneration || shuttingDown) return;
      const pct = Number(percent) || 0;
      const bucket = pct >= 99 ? 100 : Math.floor(pct / 25) * 25;
      if (bucket !== lastLoadingBucket) {
        lastLoadingBucket = bucket;
        logInfo(`Cargando WhatsApp Web (${pct}%)${message ? `: ${message}` : ''}`);
      }
    });

    client.on('change_state', (state) => {
      if (gen !== clientGeneration || shuttingDown) return;
      logInfo(`Estado interno WhatsApp Web: ${state}`);
    });

    client.on('authenticated', () => {
      if (gen !== clientGeneration || shuttingDown) return;
      botState.status = 'authenticated';
      botState.qr_raw = '';
      botState.last_error = '';
      logInfo(
        `Sesión de WhatsApp autenticada; esperando señal ready (watchdog ${Math.round(authReadyTimeoutMs / 1000)}s)...`
      );
      watchdog.armAuthenticated();
      if (dashboard) dashboard.notifyStatus();
    });

    client.on('auth_failure', (msg) => {
      if (gen !== clientGeneration || shuttingDown) return;
      watchdog.cancel();
      botState.status = 'auth_failure';
      botState.last_error = String(msg || 'Fallo de autenticación');
      logError(`Fallo de autenticación WhatsApp: ${msg}`);
      if (dashboard) dashboard.notifyStatus();
    });

    client.on('disconnected', (reason) => {
      if (gen !== clientGeneration || shuttingDown) return;
      botState.status = 'disconnected';
      botState.qr_raw = '';
      botState.last_error = String(reason || '');
      logWarn(`WhatsApp desconectado: ${reason}`);
      if (isRecoverableDisconnect(reason)) {
        const delayMs = watchdog.scheduleReconnect(`disconnected:${reason || 'unknown'}`);
        if (delayMs !== false) {
          logWarn(`Reconexión automática programada en ${Math.round(delayMs / 1000)}s...`);
        }
      } else {
        watchdog.cancel();
        logError('Sesión cerrada desde el teléfono (LOGOUT). Escanea un nuevo QR desde el panel web.');
      }
      if (dashboard) dashboard.notifyStatus();
    });

    client.on('ready', async () => {
      if (gen !== clientGeneration || shuttingDown) return;
      watchdog.markReady();
      botState.status = 'ready';
      botState.qr_raw = '';
      botState.last_error = '';
      logInfo('Cliente whatsapp-web.js conectado y listo.');
      if (dashboard) dashboard.notifyStatus();

      try {
        const chats = await client.getChats();
        if (gen !== clientGeneration || shuttingDown) return;
        monitoredChatEntries = [];
        for (const chat of chats) {
          if (!chat.isGroup) continue;
          const groupInfo = groupLookup.get(normalizeGroupName(chat.name));
          if (groupInfo) {
            monitoredChatEntries.push({ chat, groupInfo });
          }
        }

        botState.monitored_groups = monitoredChatEntries.map((entry) => ({
          name: entry.chat.name,
          zona: entry.groupInfo.zona,
        }));
        const foundNames = botState.monitored_groups.map((g) => `${g.name} (zona ${g.zona})`);
        logInfo(`Grupos monitoreados encontrados: ${foundNames.join(', ') || 'ninguno'}`);
        if (dashboard) dashboard.notifyStatus();

        await runCatchupOnChats();
      } catch (err) {
        logError(`Error en catch-up inicial de grupos: ${err.message}`);
      }
    });

    client.on('message_create', async (msg) => {
      if (gen !== clientGeneration || shuttingDown) return;
      try {
        const isImage = Boolean(msg.hasMedia && msg.type === 'image');
        const rawBody = typeof msg.body === 'string' ? msg.body.trim() : '';
        const isText = Boolean(!msg.hasMedia && rawBody);
        if (!isImage && !isText) return;
        if (msg.fromMe && !config.wa_process_own_photos) return;
        if (isText && msg.fromMe && isLikelyBotReply(rawBody)) return;
        if (isText && followupBuffer.pendingCount() === 0) return;

        const chat = await msg.getChat();
        if (!chat || !chat.isGroup) return;

        const groupInfo = groupLookup.get(normalizeGroupName(chat.name));
        if (!groupInfo) return;

        const chatKey = (chat.id && chat.id._serialized) || normalizeGroupName(chat.name);
        const senderKey = msg.author || msg.from || (msg.fromMe ? 'me' : 'unknown');
        const bufferKey = `${chatKey}::${senderKey}`;

        if (isImage) {
          const buffered = followupBuffer.addPhoto(bufferKey, { msg, chat, groupInfo });
          if (buffered) {
            logInfo(
              `Foto recibida en '${chat.name}'; esperando hasta ${Math.round(followupWindowMs / 1000)}s por texto aclaratorio (msg=${getPrimaryMessageId(msg)}).`
            );
          }
          return;
        }

        if (followupBuffer.attachText(bufferKey, rawBody)) {
          logInfo(`Texto aclaratorio asociado a foto pendiente en '${chat.name}': '${rawBody.slice(0, 80)}'`);
        }
      } catch (err) {
        logError(`Error recibiendo message_create: ${err.message}`);
      }
    });

    watchdog.armStarting();
    void client.initialize().catch((err) => {
      if (gen !== clientGeneration || shuttingDown) return;
      botState.status = 'error';
      botState.last_error = err.message;
      logError(`Error inicializando cliente WhatsApp: ${err.message}`);
      const delayMs = watchdog.scheduleReconnect('init_error');
      if (delayMs !== false) {
        logWarn(`Reintento automático de WhatsApp programado en ${Math.round(delayMs / 1000)}s...`);
      }
      if (dashboard) dashboard.notifyStatus();
    });
  }

  async function restartWhatsAppClient(clearSession = false) {
    if (restartingPromise) {
      if (!clearSession) {
        return restartingPromise;
      }
      try {
        await restartingPromise;
      } catch {
        // ignore previous restart error before clearing session
      }
    }

    restartingPromise = (async () => {
      watchdog.cancel();
      clientGeneration += 1;
      logWarn(
        clearSession ? 'Cerrando sesión de WhatsApp para generar nuevo QR...' : 'Reiniciando cliente WhatsApp...'
      );
      const oldClient = activeClient;
      activeClient = null;
      if (oldClient) {
        if (clearSession && botState.status === 'ready') {
          try {
            await oldClient.logout();
          } catch (err) {
            logWarn(`logout() devolvió aviso: ${err.message}`);
          }
        }
        try {
          await Promise.race([
            oldClient.destroy(),
            sleep(15_000).then(() => {
              throw new Error('Timeout de 15s cerrando cliente Chromium anterior');
            }),
          ]);
        } catch (err) {
          logWarn(`Error destruyendo cliente anterior: ${err.message}`);
        }
      }
      if (clearSession && fs.existsSync(config.wwebjs_auth_dir)) {
        fs.rmSync(config.wwebjs_auth_dir, { recursive: true, force: true });
        fs.mkdirSync(config.wwebjs_auth_dir, { recursive: true });
      }
      if (!shuttingDown) {
        createAndStartWhatsAppClient();
      }
    })();

    try {
      await restartingPromise;
    } finally {
      restartingPromise = null;
    }
  }

  dashboard = createDashboardServer({
    config,
    worker,
    getBotState: () => ({ ...botState }),
    actions: {
      pause: async () => {
        botState.paused = true;
        logWarn('Cola FIFO pausada manualmente desde el panel web.');
        return { paused: true };
      },
      resume: async () => {
        botState.paused = false;
        logInfo('Cola FIFO reanudada desde el panel web.');
        void drainQueue();
        return { paused: false };
      },
      catchup: async () => runCatchupOnChats(Math.max(2, Number(config.wa_process_last_on_start || 2))),
      restart: async () => {
        await restartWhatsAppClient(false);
        return { restarted: true };
      },
      logout: async () => {
        await restartWhatsAppClient(true);
        return { logged_out: true };
      },
      sendGroupReply,
      applyRuntimeConfig: async (updated) => {
        if (!updated || typeof updated !== 'object') return;
        const fields = [
          'dry_run',
          'bot_db_user_label',
          'gemini_model',
          'gemini_api_key_configured',
          'gemini_api_key_hint',
          'available_gemini_models',
          'wa_groups',
          'wa_group_servired',
          'wa_group_multired',
          'wa_process_own_photos',
          'wa_reply_in_dry_run',
          'wa_process_last_on_start',
          'wa_followup_text_seconds',
          'min_confidence',
          'require_price_match',
          'price_tolerance_cop',
          'require_anulado_mark',
          'dashboard_password',
        ];
        for (const key of fields) {
          if (key in updated) {
            config[key] = updated[key];
          }
        }
        rebuildGroupLookup();
        followupBuffer.setWindowMs(Math.max(0, Number(config.wa_followup_text_seconds ?? 6)) * 1000);
        if (activeClient && botState.status === 'ready') {
          try {
            const chats = await activeClient.getChats();
            monitoredChatEntries = [];
            for (const chat of chats) {
              if (!chat.isGroup) continue;
              const groupInfo = groupLookup.get(normalizeGroupName(chat.name));
              if (groupInfo) {
                monitoredChatEntries.push({ chat, groupInfo });
              }
            }
            botState.monitored_groups = monitoredChatEntries.map((entry) => ({
              name: entry.chat.name,
              zona: entry.groupInfo.zona,
            }));
          } catch (err) {
            logWarn(`No se pudo refrescar lista de grupos tras guardar configuración: ${err.message}`);
          }
        }
        logInfo('Configuración operativa aplicada en vivo desde el panel web.');
      },
    },
  });

  for (const early of pythonEarlyLogs) {
    dashboard.pushLog(early.level, 'python', early.line);
  }

  const dashHost = config.dashboard_host || '0.0.0.0';
  const dashPort = Number(config.dashboard_port || 8080);
  const dashInfo = await dashboard.start(dashHost, dashPort);

  console.log('\n============================================================');
  console.log('Panel web disponible en:');
  for (const url of dashInfo.urls) {
    console.log(`  -> ${url}`);
  }
  console.log('============================================================\n');

  logInfo(`Chrome detectado: ${chromePath} (headless=${headless})`);
  logInfo(`Modo: ${config.dry_run ? 'DRY-RUN (simulación)' : 'PRODUCCIÓN (anulaciones reales)'}`);
  logInfo(`Backend: ${config.backend_mode} | Procesar fotos propias: ${config.wa_process_own_photos ? 'SÍ' : 'NO'}`);
  if (config.wa_alert_phone || config.wa_alert_phone_offhours_39628 || config.wa_alert_phone_offhours_39627) {
    logInfo(
      `Alertas privadas WhatsApp: principal=${config.wa_alert_phone || 'N/A'} | fuera de horario Jamundí=${config.wa_alert_phone_offhours_39628 || 'N/A'} | Yumbo=${config.wa_alert_phone_offhours_39627 || 'N/A'}`
    );
  }

  async function shutdown(signalName) {
    if (shuttingDown) return;
    shuttingDown = true;
    watchdog.cancel();
    logInfo(`Recibida señal ${signalName}; cerrando puente...`);
    followupBuffer.clearAll();
    if (activeClient) {
      try {
        await activeClient.destroy();
      } catch (err) {
        logWarn(`Error cerrando cliente WhatsApp: ${err.message}`);
      }
    }
    if (dashboard) {
      try {
        await dashboard.close();
      } catch {
        // ignore
      }
    }
    try {
      worker.py.stdin.end();
    } catch {
      // ignore
    }
    process.exit(0);
  }

  process.on('SIGINT', () => void shutdown('SIGINT'));
  process.on('SIGTERM', () => void shutdown('SIGTERM'));

  createAndStartWhatsAppClient();
}

if (require.main === module) {
  main().catch((err) => {
    console.error(`[wa_bridge] ${new Date().toISOString()} [ERROR] Fallo fatal en wa_bridge: ${err.stack || err.message}`);
    process.exit(1);
  });
}

module.exports = {
  cleanStaleChromiumLocks,
};

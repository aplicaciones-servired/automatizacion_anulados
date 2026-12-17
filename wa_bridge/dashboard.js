'use strict';

const crypto = require('crypto');
const fs = require('fs');
const http = require('http');
const os = require('os');
const path = require('path');

const QRCode = require('qrcode-terminal/vendor/QRCode');
const QRErrorCorrectLevel = require('qrcode-terminal/vendor/QRCode/QRErrorCorrectLevel');

const PUBLIC_DIR = path.join(__dirname, 'public');
const PUBLIC_INDEX_PATH = path.join(PUBLIC_DIR, 'index.html');
const STATIC_MIME_TYPES = {
  '.html': 'text/html; charset=utf-8',
  '.css': 'text/css; charset=utf-8',
  '.js': 'application/javascript; charset=utf-8',
  '.mjs': 'application/javascript; charset=utf-8',
  '.svg': 'image/svg+xml',
  '.json': 'application/json; charset=utf-8',
  '.png': 'image/png',
  '.ico': 'image/x-icon',
};
const COOKIE_NAME = 'bot_anulados_session';
const SESSION_TTL_MS = 7 * 24 * 60 * 60 * 1000;
const MAX_LOGS = 300;
const NO_CACHE_HEADERS = {
  'Cache-Control': 'no-store, no-cache, must-revalidate, max-age=0',
  Pragma: 'no-cache',
  Expires: '0',
  'CDN-Cache-Control': 'no-store',
  'Cloudflare-CDN-Cache-Control': 'no-store',
};

function getAssetVersion() {
  try {
    const appStat = fs.statSync(path.join(PUBLIC_DIR, 'js', 'App.js'));
    return String(Math.floor(appStat.mtimeMs));
  } catch {
    return String(Date.now());
  }
}

function rewriteJsImports(source, version) {
  return String(source || '').replace(
    /(\bfrom\s+["'])(\.\.?\/[^"'?]+\.m?js)(["'])/g,
    `$1$2?v=${version}$3`
  );
}

function serveStaticAsset(res, pathname) {
  const rel = pathname.replace(/^\/+/, '');
  const resolved = path.resolve(PUBLIC_DIR, rel);
  const publicPrefix = PUBLIC_DIR.endsWith(path.sep) ? PUBLIC_DIR : `${PUBLIC_DIR}${path.sep}`;
  if (resolved !== PUBLIC_DIR && !resolved.startsWith(publicPrefix)) {
    res.writeHead(403, { 'Content-Type': 'text/plain; charset=utf-8' });
    res.end('Acceso denegado.');
    return;
  }
  if (!fs.existsSync(resolved) || !fs.statSync(resolved).isFile()) {
    res.writeHead(404, { 'Content-Type': 'text/plain; charset=utf-8' });
    res.end('Recurso no encontrado.');
    return;
  }
  const ext = path.extname(resolved).toLowerCase();
  const mimeType = STATIC_MIME_TYPES[ext] || 'application/octet-stream';
  if (ext === '.js' || ext === '.mjs') {
    const version = getAssetVersion();
    const content = rewriteJsImports(fs.readFileSync(resolved, 'utf8'), version);
    res.writeHead(200, {
      'Content-Type': mimeType,
      ...NO_CACHE_HEADERS,
    });
    res.end(content);
    return;
  }
  res.writeHead(200, {
    'Content-Type': mimeType,
    ...NO_CACHE_HEADERS,
  });
  fs.createReadStream(resolved).pipe(res);
}

function generateQrSvg(qrText) {
  if (!qrText) return '';
  const qr = new QRCode(-1, QRErrorCorrectLevel.L);
  qr.addData(String(qrText));
  qr.make();
  const count = qr.getModuleCount();
  const margin = 3;
  const size = count + margin * 2;
  const pathParts = [];
  for (let r = 0; r < count; r += 1) {
    for (let c = 0; c < count; c += 1) {
      if (qr.isDark(r, c)) {
        pathParts.push(`M${c + margin},${r + margin}h1v1h-1z`);
      }
    }
  }
  return (
    `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ${size} ${size}" ` +
    `shape-rendering="crispEdges" role="img" aria-label="Código QR de WhatsApp">` +
    `<rect width="${size}" height="${size}" fill="#ffffff"/>` +
    `<path d="${pathParts.join('')}" fill="#0f172a"/>` +
    `</svg>`
  );
}

function getAccessUrls(host, port) {
  const urls = [];
  const seen = new Set();
  const addUrl = (url) => {
    if (!seen.has(url)) {
      seen.add(url);
      urls.push(url);
    }
  };

  addUrl(`http://localhost:${port}`);
  if (host && !['0.0.0.0', '::', '127.0.0.1', 'localhost'].includes(host)) {
    addUrl(`http://${host}:${port}`);
  }

  const ifaces = os.networkInterfaces();
  for (const list of Object.values(ifaces)) {
    for (const iface of list || []) {
      if (iface && iface.family === 'IPv4' && !iface.internal) {
        addUrl(`http://${iface.address}:${port}`);
      }
    }
  }
  return urls;
}

function parseCookies(req) {
  const raw = req.headers.cookie || '';
  const result = {};
  for (const part of raw.split(';')) {
    const idx = part.indexOf('=');
    if (idx <= 0) continue;
    const key = part.slice(0, idx).trim();
    const val = part.slice(idx + 1).trim();
    result[key] = decodeURIComponent(val);
  }
  return result;
}

function sha256Digest(text) {
  return crypto.createHash('sha256').update(String(text || ''), 'utf8').digest();
}

function readJsonBody(req, maxBytes = 64 * 1024) {
  return new Promise((resolve, reject) => {
    const chunks = [];
    let total = 0;
    req.on('data', (chunk) => {
      total += chunk.length;
      if (total > maxBytes) {
        reject(new Error('Body demasiado grande'));
        req.destroy();
        return;
      }
      chunks.push(chunk);
    });
    req.on('end', () => {
      if (chunks.length === 0) {
        resolve({});
        return;
      }
      try {
        resolve(JSON.parse(Buffer.concat(chunks).toString('utf8')));
      } catch {
        reject(new Error('JSON inválido'));
      }
    });
    req.on('error', reject);
  });
}

function csvEscape(value) {
  const str = String(value === null || value === undefined ? '' : value);
  if (/[",\r\n]/.test(str)) {
    return `"${str.replace(/"/g, '""')}"`;
  }
  return str;
}

function parseImageDataUrl(dataUrl) {
  const raw = String(dataUrl || '').trim();
  const match = /^data:image\/(jpeg|jpg|png|webp);base64,([A-Za-z0-9+/=\r\n]+)$/i.exec(raw);
  if (!match) {
    throw new Error('Formato de imagen inválido. Use PNG, JPG o WEBP.');
  }
  const subType = match[1].toLowerCase();
  const ext = subType === 'png' ? '.png' : subType === 'webp' ? '.webp' : '.jpg';
  const buffer = Buffer.from(match[2].replace(/\s+/g, ''), 'base64');
  if (!buffer.length) {
    throw new Error('La imagen enviada está vacía.');
  }
  if (buffer.length > 12 * 1024 * 1024) {
    throw new Error('La imagen supera el tamaño máximo permitido (12 MB).');
  }
  return { buffer, ext };
}

function sanitizeConfig(config) {
  const waGroups = config.wa_groups || {};
  const waGroupServired =
    config.wa_group_servired ||
    Object.entries(waGroups).find(([, z]) => String(z) === '39628')?.[0] ||
    '';
  const waGroupMultired =
    config.wa_group_multired ||
    Object.entries(waGroups).find(([, z]) => String(z) === '39627')?.[0] ||
    '';
  return {
    backend_mode: config.backend_mode,
    bot_db_user_label: config.bot_db_user_label,
    dry_run: Boolean(config.dry_run),
    gemini_model: config.gemini_model,
    gemini_api_key_configured: Boolean(config.gemini_api_key_configured),
    gemini_api_key_hint: config.gemini_api_key_hint || '',
    available_gemini_models: Array.isArray(config.available_gemini_models)
      ? config.available_gemini_models
      : [],
    wa_groups: waGroups,
    wa_group_servired: waGroupServired,
    wa_group_multired: waGroupMultired,
    wa_process_own_photos: Boolean(config.wa_process_own_photos),
    wa_reply_in_dry_run: Boolean(config.wa_reply_in_dry_run),
    wa_alert_phone: config.wa_alert_phone || '',
    wa_alert_phone_offhours_39628: config.wa_alert_phone_offhours_39628 || '',
    wa_alert_phone_offhours_39627: config.wa_alert_phone_offhours_39627 || '',
    wa_process_last_on_start: Number(config.wa_process_last_on_start || 0),
    wa_followup_text_seconds: Number(config.wa_followup_text_seconds ?? 6),
    min_confidence: Number(config.min_confidence || 0.75),
    require_price_match: Boolean(config.require_price_match),
    price_tolerance_cop: Number(config.price_tolerance_cop || 0),
    require_anulado_mark: config.require_anulado_mark !== false,
    dashboard_host: config.dashboard_host || '0.0.0.0',
    dashboard_port: Number(config.dashboard_port || 8080),
    auth_enabled: Boolean(config.dashboard_password && String(config.dashboard_password).length > 0),
  };
}

function createDashboardServer({ config, worker, getBotState, actions }) {
  const logs = [];
  let nextLogId = 1;
  const sseClients = new Set();
  const sessionSecret = crypto.randomBytes(32);
  const startedAtMs = Date.now();

  function isAuthEnabled() {
    return Boolean(config.dashboard_password && String(config.dashboard_password).length > 0);
  }

  let cachedQrRaw = '';
  let cachedQrSvg = '';

  function getQrSvg(qrRaw) {
    if (!qrRaw) {
      cachedQrRaw = '';
      cachedQrSvg = '';
      return '';
    }
    if (qrRaw !== cachedQrRaw) {
      cachedQrRaw = qrRaw;
      try {
        cachedQrSvg = generateQrSvg(qrRaw);
      } catch {
        cachedQrSvg = '';
      }
    }
    return cachedQrSvg;
  }

  function signSession(expMs) {
    const payload = String(expMs);
    const sig = crypto.createHmac('sha256', sessionSecret).update(payload).digest('hex');
    return `${payload}.${sig}`;
  }

  function verifySession(token) {
    if (!token || typeof token !== 'string') return false;
    const parts = token.split('.');
    if (parts.length !== 2) return false;
    const [expStr, sigHex] = parts;
    const expMs = Number(expStr);
    if (!Number.isFinite(expMs) || expMs < Date.now()) return false;
    const expected = crypto.createHmac('sha256', sessionSecret).update(expStr).digest('hex');
    const a = Buffer.from(sigHex, 'utf8');
    const b = Buffer.from(expected, 'utf8');
    if (a.length !== b.length) return false;
    return crypto.timingSafeEqual(a, b);
  }

  function isAuthenticated(req) {
    if (!isAuthEnabled()) return true;
    const cookies = parseCookies(req);
    return verifySession(cookies[COOKIE_NAME]);
  }

  function sendJson(res, statusCode, data, extraHeaders = {}) {
    const body = JSON.stringify(data);
    res.writeHead(statusCode, {
      'Content-Type': 'application/json; charset=utf-8',
      'Cache-Control': 'no-store',
      ...extraHeaders,
    });
    res.end(body);
  }

  function buildStatusPayload() {
    const state = getBotState ? getBotState() : {};
    return {
      status: state.status || 'starting',
      qr_svg: getQrSvg(state.qr_raw || ''),
      qr_updated_at: state.qr_updated_at || null,
      paused: Boolean(state.paused),
      queue_length: Number(state.queue_length || 0),
      current_item: state.current_item || null,
      monitored_groups: Array.isArray(state.monitored_groups) ? state.monitored_groups : [],
      last_error: state.last_error || '',
      started_at: new Date(startedAtMs).toISOString(),
      uptime_sec: Math.floor((Date.now() - startedAtMs) / 1000),
      config: sanitizeConfig(config),
    };
  }

  function broadcast(eventName, data) {
    if (sseClients.size === 0) return;
    const payload = `event: ${eventName}\ndata: ${JSON.stringify(data)}\n\n`;
    for (const clientRes of sseClients) {
      try {
        clientRes.write(payload);
      } catch {
        sseClients.delete(clientRes);
      }
    }
  }

  function pushLog(level, source, message) {
    const entry = {
      id: nextLogId,
      ts: new Date().toISOString(),
      level: String(level || 'INFO').toUpperCase(),
      source: String(source || 'wa_bridge'),
      message: String(message || ''),
    };
    nextLogId += 1;
    logs.push(entry);
    if (logs.length > MAX_LOGS) {
      logs.shift();
    }
    broadcast('log', entry);
    return entry;
  }

  const heartbeatTimer = setInterval(() => {
    for (const clientRes of sseClients) {
      try {
        clientRes.write(': ping\n\n');
      } catch {
        sseClients.delete(clientRes);
      }
    }
  }, 20000);
  if (typeof heartbeatTimer.unref === 'function') {
    heartbeatTimer.unref();
  }

  const server = http.createServer(async (req, res) => {
    const urlObj = new URL(req.url || '/', `http://${req.headers.host || 'localhost'}`);
    const pathname = urlObj.pathname;
    const method = req.method || 'GET';

    try {
      if (method === 'GET' && pathname === '/') {
        if (!fs.existsSync(PUBLIC_INDEX_PATH)) {
          res.writeHead(404, { 'Content-Type': 'text/plain; charset=utf-8' });
          res.end('Interfaz web no encontrada.');
          return;
        }
        const version = getAssetVersion();
        const html = fs
          .readFileSync(PUBLIC_INDEX_PATH, 'utf8')
          .replace(/(href="\/css\/[^"?]+\.css)"/g, `$1?v=${version}"`)
          .replace(/(src="\/js\/main\.js)"/g, `$1?v=${version}"`);
        res.writeHead(200, {
          'Content-Type': 'text/html; charset=utf-8',
          ...NO_CACHE_HEADERS,
        });
        res.end(html);
        return;
      }

      if (
        method === 'GET' &&
        (pathname.startsWith('/css/') || pathname.startsWith('/js/') || pathname.startsWith('/assets/'))
      ) {
        serveStaticAsset(res, pathname);
        return;
      }

      if (method === 'GET' && pathname === '/api/health') {
        const state = getBotState ? getBotState() : {};
        sendJson(res, 200, {
          ok: true,
          status: state.status || 'starting',
          uptime_sec: Math.floor((Date.now() - startedAtMs) / 1000),
        });
        return;
      }

      if (method === 'GET' && pathname === '/api/auth/me') {
        sendJson(res, 200, {
          auth_required: isAuthEnabled(),
          authenticated: isAuthenticated(req),
        });
        return;
      }

      if (method === 'POST' && pathname === '/api/login') {
        if (!isAuthEnabled()) {
          sendJson(res, 200, { ok: true, auth_required: false });
          return;
        }
        const body = await readJsonBody(req);
        const givenHash = sha256Digest(body.password || '');
        const expectedHash = sha256Digest(config.dashboard_password);
        if (!crypto.timingSafeEqual(givenHash, expectedHash)) {
          sendJson(res, 401, { ok: false, error: 'Contraseña incorrecta.' });
          return;
        }
        const token = signSession(Date.now() + SESSION_TTL_MS);
        const isHttps =
          String(req.headers['x-forwarded-proto'] || '').split(',')[0].trim().toLowerCase() === 'https' ||
          Boolean(req.socket && req.socket.encrypted);
        const secureFlag = isHttps ? '; Secure' : '';
        const cookie = `${COOKIE_NAME}=${encodeURIComponent(token)}; HttpOnly; SameSite=Lax; Path=/; Max-Age=${Math.floor(SESSION_TTL_MS / 1000)}${secureFlag}`;
        sendJson(res, 200, { ok: true }, { 'Set-Cookie': cookie });
        return;
      }

      if (method === 'POST' && pathname === '/api/logout') {
        const isHttps =
          String(req.headers['x-forwarded-proto'] || '').split(',')[0].trim().toLowerCase() === 'https' ||
          Boolean(req.socket && req.socket.encrypted);
        const secureFlag = isHttps ? '; Secure' : '';
        const cookie = `${COOKIE_NAME}=; HttpOnly; SameSite=Lax; Path=/; Max-Age=0${secureFlag}`;
        sendJson(res, 200, { ok: true }, { 'Set-Cookie': cookie });
        return;
      }

      if (pathname.startsWith('/api/') && !isAuthenticated(req)) {
        sendJson(res, 401, { error: 'No autorizado. Inicia sesión primero.' });
        return;
      }

      if (method === 'GET' && pathname === '/api/status') {
        sendJson(res, 200, buildStatusPayload());
        return;
      }

      if (method === 'GET' && pathname === '/api/events') {
        res.writeHead(200, {
          'Content-Type': 'text/event-stream; charset=utf-8',
          'Cache-Control': 'no-cache, no-transform',
          Connection: 'keep-alive',
          'X-Accel-Buffering': 'no',
        });
        sseClients.add(res);
        res.write(`event: status\ndata: ${JSON.stringify(buildStatusPayload())}\n\n`);
        req.on('close', () => {
          sseClients.delete(res);
        });
        return;
      }

      if (method === 'GET' && pathname === '/api/logs') {
        sendJson(res, 200, { items: logs.slice(-MAX_LOGS) });
        return;
      }

      if (method === 'GET' && pathname === '/api/stats') {
        const resp = await worker.sendCommand({ cmd: 'get_stats' });
        sendJson(res, 200, resp.stats || {});
        return;
      }

      if (method === 'GET' && pathname === '/api/reports/daily') {
        const resp = await worker.sendCommand({
          cmd: 'get_daily_report',
          date_from: urlObj.searchParams.get('from') || '',
          date_to: urlObj.searchParams.get('to') || '',
          zona: urlObj.searchParams.get('zona') || '',
        });
        sendJson(res, 200, resp.report || {});
        return;
      }

      if (method === 'GET' && pathname === '/api/reports/daily.csv') {
        const resp = await worker.sendCommand({
          cmd: 'get_daily_report',
          date_from: urlObj.searchParams.get('from') || '',
          date_to: urlObj.searchParams.get('to') || '',
          zona: urlObj.searchParams.get('zona') || '',
        });
        const report = resp.report || {};
        const cols = [
          'day',
          'total',
          'anulados',
          'valor_anulado',
          'servired_anulados',
          'servired_valor',
          'multired_anulados',
          'multired_valor',
          'revision',
          'rechazados',
          'errores',
          'duplicados',
        ];
        const lines = [cols.join(',')];
        for (const item of report.days || []) {
          lines.push(cols.map((col) => csvEscape(item[col])).join(','));
        }
        const csvContent = `\uFEFF${lines.join('\r\n')}\r\n`;
        const fileLabel =
          report.date_from && report.date_to
            ? `${report.date_from}_a_${report.date_to}`
            : 'resumen_diario';
        res.writeHead(200, {
          'Content-Type': 'text/csv; charset=utf-8',
          'Content-Disposition': `attachment; filename="resumen_anulados_${fileLabel}.csv"`,
          'Cache-Control': 'no-store',
        });
        res.end(csvContent);
        return;
      }

      if (method === 'GET' && pathname === '/api/reports/meta') {
        const resp = await worker.sendCommand({ cmd: 'get_report_metadata' });
        sendJson(res, 200, resp.metadata || {});
        return;
      }

      if (method === 'POST' && pathname === '/api/reports/query') {
        const body = await readJsonBody(req, 128 * 1024);
        const resp = await worker.sendCommand({
          cmd: 'run_custom_report',
          query: body && typeof body === 'object' ? body : {},
        });
        sendJson(res, 200, resp.report || {});
        return;
      }

      if (method === 'POST' && pathname === '/api/reports/export') {
        const body = await readJsonBody(req, 128 * 1024);
        const format = String((body && body.format) || 'csv').toLowerCase();
        const query = body && body.query && typeof body.query === 'object' ? body.query : body || {};
        const resp = await worker.sendCommand({
          cmd: 'export_custom_report',
          format,
          query,
        });
        const buffer = Buffer.from(String(resp.data_base64 || ''), 'base64');
        const safeFilename = String(resp.filename || `reporte.${format}`).replace(/["\r\n]/g, '');
        res.writeHead(200, {
          'Content-Type': resp.content_type || 'application/octet-stream',
          'Content-Disposition': `attachment; filename="${safeFilename}"`,
          'Cache-Control': 'no-store',
        });
        res.end(buffer);
        return;
      }

      if (method === 'GET' && pathname === '/api/records') {
        const resp = await worker.sendCommand({
          cmd: 'list_records',
          estado: urlObj.searchParams.get('estado') || '',
          zona: urlObj.searchParams.get('zona') || '',
          search: urlObj.searchParams.get('search') || '',
          limit: Number(urlObj.searchParams.get('limit') || 50),
          offset: Number(urlObj.searchParams.get('offset') || 0),
        });
        sendJson(res, 200, { total: resp.total || 0, items: resp.items || [] });
        return;
      }

      if (method === 'GET' && pathname === '/api/records/export.csv') {
        const resp = await worker.sendCommand({
          cmd: 'list_records',
          estado: urlObj.searchParams.get('estado') || '',
          zona: urlObj.searchParams.get('zona') || '',
          search: urlObj.searchParams.get('search') || '',
          limit: 2000,
          offset: 0,
        });
        const cols = [
          'id',
          'created_at',
          'grupo',
          'zona',
          'remitente',
          'serie',
          'numero',
          'motivo',
          'nota',
          'observaciones',
          'valor',
          'estado',
          'codigo_generado',
          'detalle',
          'resuelto_at',
          'resuelto_nota',
          'foto_name',
        ];
        const lines = [cols.join(',')];
        for (const item of resp.items || []) {
          lines.push(cols.map((col) => csvEscape(item[col])).join(','));
        }
        const csvContent = `\uFEFF${lines.join('\r\n')}\r\n`;
        res.writeHead(200, {
          'Content-Type': 'text/csv; charset=utf-8',
          'Content-Disposition': 'attachment; filename="anulados_registros.csv"',
          'Cache-Control': 'no-store',
        });
        res.end(csvContent);
        return;
      }

      if (method === 'POST' && /^\/api\/records\/\d+\/reprocess$/.test(pathname)) {
        const recordId = Number(pathname.split('/')[3]);
        const body = await readJsonBody(req);
        const cmdPayload = {
          cmd: 'reprocess_record',
          record_id: recordId,
        };
        if (body.texto_mensaje !== undefined && body.texto_mensaje !== null) {
          cmdPayload.texto_mensaje = String(body.texto_mensaje);
        }
        const resp = await worker.sendCommand(cmdPayload);
        let waReply = null;
        if (body.send_wa_reply !== false && resp.reply_text && actions && typeof actions.sendGroupReply === 'function') {
          waReply = await actions.sendGroupReply({
            grupo: resp.grupo || '',
            zona: resp.zona || '',
            replyText: resp.reply_text,
            originalWaMessageId: resp.original_wa_message_id || '',
          });
        }
        broadcast('record_processed', {
          record_id: recordId,
          grupo: resp.grupo || '',
          outcomes: resp.outcomes || [],
        });
        sendJson(res, 200, { ok: true, ...resp, wa_reply: waReply });
        return;
      }

      if (method === 'POST' && /^\/api\/records\/\d+\/manual-annul$/.test(pathname)) {
        const recordId = Number(pathname.split('/')[3]);
        const body = await readJsonBody(req);
        const resp = await worker.sendCommand({
          cmd: 'manual_annul_record',
          record_id: recordId,
          serie: body.serie || '',
          numero: body.numero || '',
          motivo: body.motivo || '',
          nota: body.nota || '',
          observaciones: body.observaciones || '',
          valor_foto: body.valor_foto ?? null,
        });
        let waReply = null;
        if (body.send_wa_reply !== false && resp.reply_text && actions && typeof actions.sendGroupReply === 'function') {
          waReply = await actions.sendGroupReply({
            grupo: resp.grupo || '',
            zona: resp.zona || '',
            replyText: resp.reply_text,
            originalWaMessageId: resp.original_wa_message_id || '',
          });
        }
        broadcast('record_processed', {
          record_id: recordId,
          grupo: resp.grupo || '',
          outcomes: resp.outcome ? [resp.outcome] : [],
        });
        sendJson(res, 200, { ok: true, ...resp, wa_reply: waReply });
        return;
      }

      if (method === 'POST' && /^\/api\/records\/\d+\/resolve$/.test(pathname)) {
        const recordId = Number(pathname.split('/')[3]);
        const body = await readJsonBody(req);
        const resp = await worker.sendCommand({
          cmd: 'resolve_record',
          record_id: recordId,
          resolved: body.resolved !== false,
          nota: String(body.nota || ''),
        });
        if (!resp.ok) {
          sendJson(res, 404, { error: 'Registro no encontrado.' });
          return;
        }
        broadcast('record_processed', { record_id: recordId });
        sendJson(res, 200, { ok: true, record: resp.record || null });
        return;
      }

      if ((method === 'PUT' || method === 'PATCH') && /^\/api\/records\/\d+$/.test(pathname)) {
        const recordId = Number(pathname.split('/')[3]);
        const body = await readJsonBody(req);
        const cmdPayload = {
          cmd: 'update_record',
          record_id: recordId,
          sync_db: Boolean(body.sync_db),
        };
        const editableFields = [
          'zona',
          'serie',
          'numero',
          'motivo',
          'nota',
          'observaciones',
          'valor',
          'estado',
          'codigo_generado',
          'detalle',
          'texto_mensaje',
          'remitente',
        ];
        for (const field of editableFields) {
          if (Object.prototype.hasOwnProperty.call(body, field) && body[field] !== undefined) {
            cmdPayload[field] = body[field];
          }
        }
        const resp = await worker.sendCommand(cmdPayload);
        broadcast('record_processed', { record_id: recordId });
        sendJson(res, 200, {
          ok: true,
          record: resp.record || null,
          db_synced: Boolean(resp.db_synced),
          db_message: resp.db_message || '',
        });
        return;
      }

      if (method === 'GET' && pathname.startsWith('/api/records/')) {
        const idStr = pathname.slice('/api/records/'.length);
        if (!/^\d+$/.test(idStr)) {
          sendJson(res, 400, { error: 'ID de registro inválido.' });
          return;
        }
        const resp = await worker.sendCommand({
          cmd: 'get_record',
          record_id: Number(idStr),
        });
        if (!resp.record) {
          sendJson(res, 404, { error: 'Registro no encontrado.' });
          return;
        }
        sendJson(res, 200, resp.record);
        return;
      }

      if (method === 'POST' && pathname === '/api/tools/process-photo') {
        const body = await readJsonBody(req, 18 * 1024 * 1024);
        const zona = String(body.zona || '').trim();
        if (zona !== '39628' && zona !== '39627') {
          sendJson(res, 400, { error: 'Zona inválida. Seleccione 39628 (SERVIRED) o 39627 (MULTIRED).' });
          return;
        }
        const simulate = Boolean(body.simulate);
        const { buffer, ext } = parseImageDataUrl(body.image_data_url);
        const fotosDir = path.resolve(config.fotos_dir);
        fs.mkdirSync(fotosDir, { recursive: true });
        const uniqueId = `${Date.now()}_${crypto.randomBytes(4).toString('hex')}`;
        const fileName = `web_${uniqueId}${ext}`;
        const savedPath = path.join(fotosDir, fileName);
        fs.writeFileSync(savedPath, buffer);

        let resp;
        try {
          resp = await worker.sendCommand({
            cmd: 'process_photo',
            zona,
            grupo: simulate ? 'PRUEBA WEB' : 'PANEL WEB',
            remitente: 'Panel Web',
            texto_mensaje: String(body.texto_mensaje || ''),
            foto_path: savedPath,
            wa_message_id: simulate ? null : `web:${uniqueId}`,
            persist: !simulate,
            dry_run_override: simulate ? true : null,
          });
        } finally {
          if (simulate) {
            try {
              if (fs.existsSync(savedPath)) fs.unlinkSync(savedPath);
            } catch {
              // ignore temp cleanup errors
            }
          }
        }

        if (!simulate) {
          broadcast('record_processed', {
            grupo: 'PANEL WEB',
            zona,
            outcomes: resp.outcomes || [],
          });
        }

        sendJson(res, 200, {
          ok: true,
          simulate,
          foto_name: simulate ? '' : fileName,
          reply_text: resp.reply_text || '',
          outcomes: resp.outcomes || [],
        });
        return;
      }

      if (method === 'POST' && pathname === '/api/tools/direct-analyze') {
        const body = await readJsonBody(req, 18 * 1024 * 1024);
        const zona = String(body.zona || '').trim();
        if (zona !== '39628' && zona !== '39627') {
          sendJson(res, 400, { error: 'Zona inválida. Seleccione 39628 (SERVIRED) o 39627 (MULTIRED).' });
          return;
        }
        const { buffer, ext } = parseImageDataUrl(body.image_data_url);
        const fotosDir = path.resolve(config.fotos_dir);
        fs.mkdirSync(fotosDir, { recursive: true });
        const uniqueId = `${Date.now()}_${crypto.randomBytes(4).toString('hex')}`;
        const fileName = `direct_${uniqueId}${ext}`;
        const savedPath = path.join(fotosDir, fileName);
        fs.writeFileSync(savedPath, buffer);

        const resp = await worker.sendCommand({
          cmd: 'direct_analyze_photo',
          zona,
          foto_path: savedPath,
          texto_mensaje: String(body.texto_mensaje || ''),
        });
        sendJson(res, 200, {
          ok: true,
          foto_name: fileName,
          es_anulacion: Boolean(resp.es_anulacion),
          explicacion: resp.explicacion || '',
          motor: resp.motor || '',
          suggested_zona: resp.suggested_zona || zona,
          extracted: resp.extracted || null,
          candidates: resp.candidates || [],
          lookup: resp.lookup || null,
          lookup_error: resp.lookup_error || '',
          suggested_observaciones: resp.suggested_observaciones || '',
        });
        return;
      }

      if (method === 'POST' && pathname === '/api/tools/direct-lookup') {
        const body = await readJsonBody(req);
        const zona = String(body.zona || '').trim();
        const serie = String(body.serie || '').trim();
        const numero = String(body.numero || '').trim();
        if (zona !== '39628' && zona !== '39627') {
          sendJson(res, 400, { error: 'Zona inválida. Seleccione 39628 (SERVIRED) o 39627 (MULTIRED).' });
          return;
        }
        if (!serie || !numero) {
          sendJson(res, 400, { error: 'Ingresa serie y número para consultar Oracle.' });
          return;
        }
        const resp = await worker.sendCommand({
          cmd: 'direct_lookup',
          zona,
          serie,
          numero,
        });
        sendJson(res, 200, {
          ok: true,
          lookup: resp.lookup || null,
          pdv_label: resp.pdv_label || '',
        });
        return;
      }

      if (method === 'POST' && pathname === '/api/tools/direct-insert') {
        const body = await readJsonBody(req, 18 * 1024 * 1024);
        const zona = String(body.zona || '').trim();
        if (zona !== '39628' && zona !== '39627') {
          sendJson(res, 400, { error: 'Zona inválida. Seleccione 39628 (SERVIRED) o 39627 (MULTIRED).' });
          return;
        }
        const serie = String(body.serie || '').trim();
        const numero = String(body.numero || '').trim();
        const motivo = String(body.motivo || '').trim();
        const nota = String(body.nota || '').trim();
        if (!serie || !numero || !motivo || !nota) {
          sendJson(res, 400, { error: 'Se requieren serie, número, motivo y causal para insertar en BD.' });
          return;
        }

        const fotosDir = path.resolve(config.fotos_dir);
        fs.mkdirSync(fotosDir, { recursive: true });
        let finalFotoName = '';
        let savedPath = '';

        const rawFotoName = String(body.foto_name || '').trim();
        if (rawFotoName) {
          if (
            path.basename(rawFotoName) !== rawFotoName ||
            rawFotoName.includes('..') ||
            rawFotoName.includes('/') ||
            rawFotoName.includes('\\')
          ) {
            sendJson(res, 400, { error: 'Nombre de foto inválido.' });
            return;
          }
          const candidatePath = path.resolve(fotosDir, rawFotoName);
          if (!candidatePath.startsWith(fotosDir + path.sep) || !fs.existsSync(candidatePath) || !fs.statSync(candidatePath).isFile()) {
            sendJson(res, 400, { error: 'Foto referenciada no encontrada.' });
            return;
          }
          finalFotoName = rawFotoName;
          savedPath = candidatePath;
        } else if (body.image_data_url) {
          const { buffer, ext } = parseImageDataUrl(body.image_data_url);
          const uniqueId = `${Date.now()}_${crypto.randomBytes(4).toString('hex')}`;
          finalFotoName = `direct_${uniqueId}${ext}`;
          savedPath = path.join(fotosDir, finalFotoName);
          fs.writeFileSync(savedPath, buffer);
        }

        const resp = await worker.sendCommand({
          cmd: 'direct_insert',
          zona,
          serie,
          numero,
          motivo,
          nota,
          observaciones: String(body.observaciones || ''),
          texto_mensaje: String(body.texto_mensaje || ''),
          foto_path: savedPath,
          remitente: String(body.remitente || 'Panel Web (Directo)'),
        });

        broadcast('record_processed', {
          grupo: 'INSERCION DIRECTA WEB',
          zona,
          outcomes: resp.outcome ? [resp.outcome] : [],
        });

        sendJson(res, 200, {
          ok: true,
          foto_name: finalFotoName,
          outcome: resp.outcome || null,
        });
        return;
      }

      if (method === 'GET' && pathname.startsWith('/api/photo/')) {
        const rawName = pathname.slice('/api/photo/'.length);
        let decodedName;
        try {
          decodedName = decodeURIComponent(rawName);
        } catch {
          sendJson(res, 400, { error: 'Nombre de foto inválido.' });
          return;
        }
        if (
          !decodedName ||
          path.basename(decodedName) !== decodedName ||
          decodedName.includes('..') ||
          decodedName.includes('/') ||
          decodedName.includes('\\')
        ) {
          sendJson(res, 400, { error: 'Ruta de archivo no permitida.' });
          return;
        }

        const fotosDir = path.resolve(config.fotos_dir);
        const fullPath = path.resolve(fotosDir, decodedName);
        if (!fullPath.startsWith(fotosDir + path.sep)) {
          sendJson(res, 400, { error: 'Ruta de archivo no permitida.' });
          return;
        }
        if (!fs.existsSync(fullPath) || !fs.statSync(fullPath).isFile()) {
          sendJson(res, 404, { error: 'Foto no encontrada.' });
          return;
        }
        const ext = path.extname(decodedName).toLowerCase();
        const mime =
          ext === '.png'
            ? 'image/png'
            : ext === '.webp'
              ? 'image/webp'
              : 'image/jpeg';
        res.writeHead(200, {
          'Content-Type': mime,
          'Cache-Control': 'private, max-age=3600',
        });
        fs.createReadStream(fullPath).pipe(res);
        return;
      }

      if (method === 'GET' && pathname === '/api/catalog') {
        const resp = await worker.sendCommand({
          cmd: 'list_catalog',
          zona: urlObj.searchParams.get('zona') || '',
          search: urlObj.searchParams.get('search') || '',
          limit: Number(urlObj.searchParams.get('limit') || 300),
        });
        sendJson(res, 200, { total: resp.total || 0, items: resp.items || [] });
        return;
      }

      if (method === 'POST' && pathname === '/api/catalog') {
        const body = await readJsonBody(req);
        const resp = await worker.sendCommand({
          cmd: 'upsert_catalog_pdv',
          zona: body.zona || '',
          codigo_pdv: body.codigo_pdv || '',
          nombre_pdv: body.nombre_pdv || '',
          subzona: body.subzona || '',
          direccion: body.direccion || '',
        });
        sendJson(res, 200, { ok: true, item: resp.item || null });
        return;
      }

      if (method === 'DELETE' && pathname === '/api/catalog') {
        const zona = urlObj.searchParams.get('zona') || '';
        const codigoPdv = urlObj.searchParams.get('codigo_pdv') || '';
        const resp = await worker.sendCommand({
          cmd: 'delete_catalog_pdv',
          zona,
          codigo_pdv: codigoPdv,
        });
        if (!resp.ok) {
          sendJson(res, 404, { error: 'Punto de venta no encontrado.' });
          return;
        }
        sendJson(res, 200, { ok: true });
        return;
      }

      if (method === 'GET' && pathname === '/api/learning') {
        const resp = await worker.sendCommand({
          cmd: 'list_learning',
          tipo: urlObj.searchParams.get('tipo') || '',
          zona: urlObj.searchParams.get('zona') || '',
          limit: Number(urlObj.searchParams.get('limit') || 300),
        });
        sendJson(res, 200, { summary: resp.summary || {}, items: resp.items || [] });
        return;
      }

      if (method === 'POST' && pathname === '/api/learning') {
        const body = await readJsonBody(req);
        const resp = await worker.sendCommand({
          cmd: 'add_learning',
          tipo: body.tipo || '',
          origen: 'manual',
          zona: body.zona || '',
          patron: body.patron || '',
          valor_objetivo: body.valor_objetivo || '',
          etiqueta: body.etiqueta || '',
          solicitud_id: body.solicitud_id ?? null,
        });
        sendJson(res, 200, { ok: true, item: resp.item || null });
        return;
      }

      if (method === 'POST' && /^\/api\/learning\/\d+\/toggle$/.test(pathname)) {
        const ruleId = Number(pathname.split('/')[3]);
        const body = await readJsonBody(req);
        const resp = await worker.sendCommand({
          cmd: 'toggle_learning',
          rule_id: ruleId,
          activo: Boolean(body.activo),
        });
        if (!resp.ok) {
          sendJson(res, 404, { error: 'Regla no encontrada.' });
          return;
        }
        sendJson(res, 200, { ok: true });
        return;
      }

      if (method === 'DELETE' && /^\/api\/learning\/\d+$/.test(pathname)) {
        const ruleId = Number(pathname.split('/')[3]);
        const resp = await worker.sendCommand({
          cmd: 'delete_learning',
          rule_id: ruleId,
        });
        if (!resp.ok) {
          sendJson(res, 404, { error: 'Regla no encontrada.' });
          return;
        }
        sendJson(res, 200, { ok: true });
        return;
      }

      if (method === 'GET' && pathname === '/api/settings/alerts') {
        const resp = await worker.sendCommand({ cmd: 'get_alert_settings' });
        sendJson(res, 200, { settings: resp.settings || {} });
        return;
      }

      if (method === 'POST' && pathname === '/api/settings/alerts') {
        const body = await readJsonBody(req);
        const resp = await worker.sendCommand({
          cmd: 'save_alert_settings',
          primary: body.primary || '',
          offhours_39628: body.offhours_39628 || '',
          offhours_39627: body.offhours_39627 || '',
        });
        if (resp.settings) {
          config.wa_alert_phone = resp.settings.primary || '';
          config.wa_alert_phone_offhours_39628 = resp.settings.offhours_39628 || '';
          config.wa_alert_phone_offhours_39627 = resp.settings.offhours_39627 || '';
          broadcast('status', buildStatusPayload());
        }
        sendJson(res, 200, { ok: true, settings: resp.settings || {} });
        return;
      }

      if (method === 'GET' && pathname === '/api/settings/bot') {
        const resp = await worker.sendCommand({ cmd: 'get_bot_settings' });
        sendJson(res, 200, { config: sanitizeConfig(resp.config || config) });
        return;
      }

      if (method === 'POST' && pathname === '/api/settings/bot') {
        const body = await readJsonBody(req);
        const resp = await worker.sendCommand({
          cmd: 'save_bot_settings',
          settings: body || {},
        });
        if (resp.config) {
          if (actions && typeof actions.applyRuntimeConfig === 'function') {
            await actions.applyRuntimeConfig(resp.config);
          } else {
            Object.assign(config, resp.config);
          }
          broadcast('status', buildStatusPayload());
        }
        sendJson(res, 200, { ok: true, config: sanitizeConfig(resp.config || config) });
        return;
      }

      if (method === 'POST' && pathname.startsWith('/api/control/')) {
        const actionName = pathname.slice('/api/control/'.length);
        const fn = actions && actions[actionName];
        if (typeof fn !== 'function') {
          sendJson(res, 404, { error: `Acción desconocida: ${actionName}` });
          return;
        }
        const result = await fn();
        broadcast('status', buildStatusPayload());
        sendJson(res, 200, { ok: true, result: result || null, status: buildStatusPayload() });
        return;
      }

      sendJson(res, 404, { error: 'Ruta no encontrada.' });
    } catch (err) {
      pushLog('ERROR', 'dashboard', `Error en ${method} ${pathname}: ${err.message}`);
      if (!res.headersSent) {
        sendJson(res, 500, { error: err.message || 'Error interno del servidor.' });
      }
    }
  });

  function start(host, port) {
    return new Promise((resolve, reject) => {
      server.once('error', reject);
      server.listen(Number(port), host || '0.0.0.0', () => {
        server.removeListener('error', reject);
        const addr = server.address();
        const boundPort = typeof addr === 'object' && addr ? addr.port : Number(port);
        resolve({
          port: boundPort,
          urls: getAccessUrls(host || '0.0.0.0', boundPort),
        });
      });
    });
  }

  function close() {
    clearInterval(heartbeatTimer);
    for (const clientRes of sseClients) {
      try {
        clientRes.end();
      } catch {
        // ignore
      }
    }
    sseClients.clear();
    return new Promise((resolve) => {
      server.close(() => resolve());
    });
  }

  return {
    server,
    start,
    close,
    pushLog,
    broadcast,
    notifyStatus() {
      broadcast('status', buildStatusPayload());
    },
    notifyRecordProcessed(payload) {
      broadcast('record_processed', payload || {});
    },
    buildStatusPayload,
  };
}

module.exports = {
  createDashboardServer,
  generateQrSvg,
  getAccessUrls,
  rewriteJsImports,
};

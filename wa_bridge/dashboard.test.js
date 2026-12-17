'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const http = require('node:http');
const os = require('node:os');
const path = require('node:path');
const { Sequelize } = require('sequelize');

const {
  createDashboardServer,
  initAnuladoMysqlModels,
  getModelForZona,
  generateQrSvg,
  getAccessUrls,
} = require('./dashboard');

function requestHttp(port, reqPath, options = {}) {
  return new Promise((resolve, reject) => {
    const req = http.request(
      {
        hostname: '127.0.0.1',
        port,
        path: reqPath,
        method: options.method || 'GET',
        headers: options.headers || {},
      },
      (res) => {
        const chunks = [];
        res.on('data', (c) => chunks.push(c));
        res.on('end', () => {
          const buf = Buffer.concat(chunks);
          resolve({
            status: res.statusCode,
            headers: res.headers,
            body: buf,
            text: buf.toString('utf8'),
          });
        });
      }
    );
    req.on('error', reject);
    if (options.body) {
      req.write(options.body);
    }
    req.end();
  });
}

test('Sequelize models AnuladoJamundiModel and AnuladoYumboModel initialize cleanly', () => {
  const seq = new Sequelize('testdb', 'user', 'pass', { dialect: 'mysql', logging: false });
  const models = initAnuladoMysqlModels(seq);
  assert.equal(models.jamundi.tableName, 'ANULADOS_NEW_JAMUNDI');
  assert.equal(models.yumbo.tableName, 'ANULADOS_NEW_YUMBO');
  assert.equal(getModelForZona('39628'), models.jamundi);
  assert.equal(getModelForZona('39627'), models.yumbo);
});

test('QrCodeService helpers generate valid SVG and URLs', () => {
  const svg = generateQrSvg('https://example.org/qr');
  assert.ok(svg.startsWith('<svg '));
  assert.ok(svg.includes('</svg>'));
  const urls = getAccessUrls('0.0.0.0', 8080);
  assert.ok(urls.includes('http://localhost:8080'));
});

test('Express DashboardServer handles auth, status, custom reports, export and Astro static HTML', async () => {
  const workerCalls = [];
  const fakeWorker = {
    async sendCommand(payload) {
      workerCalls.push(payload.cmd);
      if (payload.cmd === 'get_report_metadata') {
        return {
          metadata: {
            sources: [{ id: 'bot', label: 'Bot', description: 'SQLite', available: true }],
            report_types: [{ id: 'detail', label: 'Detalle', description: 'Detalle', mode: 'detail' }],
            detail_fields: [],
            metric_fields: [],
            motivos: ['MAL IMPRESO'],
            notas: ['Informacion incompleta'],
            estados_bot: ['ANULADO'],
            estados_mysql: ['REGISTRADO'],
            series: ['G1S'],
            subzonas: [],
            pdvs: [],
          },
        };
      }
      if (payload.cmd === 'run_custom_report') {
        return {
          report: {
            source: 'bot',
            report_type: payload.query?.report_type || 'detail',
            report_label: 'Detalle personalizado',
            date_from: '2026-12-17',
            date_to: '2026-12-17',
            total_matching: 1,
            returned_rows: 1,
            offset: 0,
            limit: 100,
            columns: [{ key: 'motivo', label: 'Motivo', category: 'Clasificación', data_type: 'text', default_selected: true, sortable: true, export_width: 18 }],
            rows: [{ motivo: 'MAL IMPRESO' }],
            summary: { total_records: 1, anulados: 1, fallos: 0, valor_total: 4000, valor_anulado: 4000, unique_pdvs: 1, unique_asesoras: 1 },
            chart: [],
            generated_at: '2026-12-17 12:30:00',
          },
        };
      }
      if (payload.cmd === 'export_custom_report') {
        return {
          filename: 'reporte_test.csv',
          content_type: 'text/csv; charset=utf-8',
          data_base64: Buffer.from('Motivo\r\nMAL IMPRESO\r\n', 'utf8').toString('base64'),
        };
      }
      return { ok: true };
    },
  };

  const server = createDashboardServer({
    config: {
      backend_mode: 'db',
      dry_run: false,
      dashboard_password: 'secret-panel-pass',
      fotos_dir: path.join(os.tmpdir(), 'bot_anulados_test_fotos'),
    },
    worker: fakeWorker,
    getBotState: () => ({ status: 'ready', paused: false, queue_length: 0, monitored_groups: [] }),
  });

  const info = await server.start('127.0.0.1', 0);
  try {
    // 1. /api/health es público
    const health = await requestHttp(info.port, '/api/health');
    assert.equal(health.status, 200);
    assert.equal(JSON.parse(health.text).ok, true);
    assert.equal(JSON.parse(health.text).status, 'ready');

    // 2. /api/status requiere sesión -> 401
    const unauth = await requestHttp(info.port, '/api/status');
    assert.equal(unauth.status, 401);

    // 3. Login correcto emite cookie y permite consultar endpoints
    const badLogin = await requestHttp(info.port, '/api/login', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ password: 'wrong' }),
    });
    assert.equal(badLogin.status, 401);

    const okLogin = await requestHttp(info.port, '/api/login', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ password: 'secret-panel-pass' }),
    });
    assert.equal(okLogin.status, 200);
    const setCookie = okLogin.headers['set-cookie']?.[0];
    assert.ok(setCookie && setCookie.includes('bot_anulados_session='));
    const cookieHeader = setCookie.split(';')[0];

    // 4. Report metadata, query & export autenticados
    const metaRes = await requestHttp(info.port, '/api/reports/meta', {
      headers: { Cookie: cookieHeader },
    });
    assert.equal(metaRes.status, 200);
    assert.deepEqual(JSON.parse(metaRes.text).motivos, ['MAL IMPRESO']);

    const queryRes = await requestHttp(info.port, '/api/reports/query', {
      method: 'POST',
      headers: { Cookie: cookieHeader, 'Content-Type': 'application/json' },
      body: JSON.stringify({ source: 'bot', report_type: 'detail' }),
    });
    assert.equal(queryRes.status, 200);
    assert.equal(JSON.parse(queryRes.text).total_matching, 1);

    const exportRes = await requestHttp(info.port, '/api/reports/export', {
      method: 'POST',
      headers: { Cookie: cookieHeader, 'Content-Type': 'application/json' },
      body: JSON.stringify({ format: 'csv', query: { source: 'bot', report_type: 'detail' } }),
    });
    assert.equal(exportRes.status, 200);
    assert.ok(String(exportRes.headers['content-disposition']).includes('reporte_test.csv'));
    assert.ok(exportRes.text.includes('MAL IMPRESO'));

    // 5. HTML compilado de Astro servido en /
    const rootRes = await requestHttp(info.port, '/');
    assert.equal(rootRes.status, 200);
    assert.ok(rootRes.text.includes('<!DOCTYPE html>') || rootRes.text.includes('<!doctype html>'));

    assert.deepEqual(workerCalls, ['get_report_metadata', 'run_custom_report', 'export_custom_report']);
  } finally {
    await server.close();
  }
});

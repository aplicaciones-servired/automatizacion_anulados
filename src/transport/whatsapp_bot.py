"""Bot de WhatsApp Web con Playwright para escuchar grupos y responder con el ID."""

from __future__ import annotations

import base64
from collections import deque
from dataclasses import dataclass
import io
import logging
from pathlib import Path
import re
import time
import unicodedata

from typing import TYPE_CHECKING

from PIL import Image

if TYPE_CHECKING:
    from playwright.sync_api import Page

from src.core.config import Settings
from src.business.processor import AnnulmentProcessor, format_alert_message

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class QueuedPhoto:
    """Elemento en cola FIFO pendiente de validar, anular y responder."""

    msg_id: str
    group_name: str
    zona: str
    remitente: str
    caption: str
    foto_path: Path

_FETCH_IMAGE_B64_JS = """
async (blobUrl) => {
  const resp = await fetch(blobUrl);
  const blob = await resp.blob();
  const buf = await blob.arrayBuffer();
  let binary = '';
  const bytes = new Uint8Array(buf);
  const chunk = 0x8000;
  for (let i = 0; i < bytes.length; i += chunk) {
    binary += String.fromCharCode.apply(null, bytes.subarray(i, i + chunk));
  }
  return { base64: btoa(binary), mime: blob.type || 'image/jpeg' };
}
"""

_SHARED_DOM_HELPERS_JS = """
const getMainRoot = () => {
  return (
    document.querySelector('#main') ||
    document.querySelector('[data-testid="conversation-panel-wrapper"]') ||
    document.querySelector('div[role="application"] > div > div:last-child') ||
    document.body
  );
};

const getHeaderTitle = () => {
  const main = getMainRoot();
  if (!main) return '';
  const h = main.querySelector('header span[title], header span[dir="auto"]');
  return h ? (h.getAttribute('title') || h.textContent || '').trim() : '';
};

const isOutgoingRow = (row, containerRect) => {
  if (!row) return true;
  if (row.classList.contains('message-out') || row.querySelector('.message-out')) return true;
  const dataId = row.getAttribute('data-id') || (row.querySelector('[data-id]')?.getAttribute('data-id') || '');
  if (dataId.startsWith('true_')) return true;
  if (row.querySelector('[data-icon="msg-dblcheck"], [data-icon="msg-check"], [data-icon="msg-time"]')) return true;

  // Fallback por alineación horizontal de la burbuja cuando no hay clases clásicas
  const bubble = row.querySelector('.message-in, [data-pre-plain-text]') || row.querySelector('img[src^="blob:"]')?.closest('div[class]') || row;
  const r = bubble.getBoundingClientRect();
  if (containerRect && containerRect.width > 200 && r.width > 0 && r.width < containerRect.width * 0.75) {
    const center = r.left + r.width / 2;
    const mid = containerRect.left + containerRect.width / 2;
    if (center > mid + 40 && !row.querySelector('.message-in') && !dataId.startsWith('false_')) {
      return true;
    }
  }
  return false;
};

const collectMessageRows = (includeOutgoing = false) => {
  const main = getMainRoot();
  if (!main) return [];
  const cRect = main.getBoundingClientRect();
  const selector = includeOutgoing
    ? 'div.message-in, div.message-out, [data-id^="false_"], [data-id^="true_"], [role="row"]'
    : 'div.message-in, [data-id^="false_"], [role="row"]';
  const candidates = Array.from(main.querySelectorAll(selector));
  const seenNodes = new Set();
  const rows = [];
  for (const el of candidates) {
    const row = el.closest('[data-id]') || el.closest('[role="row"]') || el;
    if (!row || seenNodes.has(row)) continue;
    seenNodes.add(row);
    // Ignorar filas fuera del panel principal si cayeron en document.body
    if (main === document.body && row.getBoundingClientRect().left < 320) continue;
    if (!includeOutgoing && isOutgoingRow(row, cRect)) continue;
    const hasContent = row.querySelector('img[src^="blob:"], img[src^="data:image/"], span.selectable-text, [data-pre-plain-text], [data-id]');
    if (!hasContent) continue;
    rows.push(row);
  }
  return rows;
};

const hashText = (str) => {
  let h = 2166136261;
  for (let i = 0; i < str.length; i++) {
    h ^= str.charCodeAt(i);
    h = Math.imul(h, 16777619);
  }
  return (h >>> 0).toString(16);
};

const resolveMsgId = (row) => {
  const holder = row.matches('[data-id]') ? row : (row.closest('[data-id]') || row.querySelector('[data-id]'));
  const dataId = holder ? holder.getAttribute('data-id') : null;
  if (dataId) {
    row.setAttribute('data-bot-msg-id', dataId);
    return dataId;
  }
  const existing = row.getAttribute('data-bot-msg-id');
  if (existing) return existing;
  const imgSrc = row.querySelector('img[src^="blob:"], img[src^="data:image/"]')?.getAttribute('src') || '';
  const pre = row.querySelector('[data-pre-plain-text]')?.getAttribute('data-pre-plain-text') || '';
  const txt = (row.innerText || '').trim().slice(0, 120);
  const fid = 'fallback_' + hashText(imgSrc + '|' + pre + '|' + txt);
  row.setAttribute('data-bot-msg-id', fid);
  return fid;
};

const isVisibleEl = (el) => {
  if (!el) return false;
  const r = el.getBoundingClientRect();
  return r.width > 0 && r.height > 0;
};

const isInsideQuoted = (el, row) => {
  const quoted = el.closest('[aria-label*="citado" i], [aria-label*="Quoted" i]');
  return Boolean(quoted && row.contains(quoted));
};

const findRowByMsgId = (msgId) => {
  if (!msgId) return null;
  for (const row of collectMessageRows(true)) {
    if (
      resolveMsgId(row) === msgId ||
      row.getAttribute('data-id') === msgId ||
      row.getAttribute('data-bot-msg-id') === msgId
    ) {
      return row;
    }
  }
  const main = getMainRoot();
  if (!main) return null;
  for (const row of main.querySelectorAll('[data-id], [data-bot-msg-id]')) {
    if (row.getAttribute('data-id') === msgId || row.getAttribute('data-bot-msg-id') === msgId) {
      return row;
    }
  }
  return null;
};

const hasNonImageMedia = (row) => {
  return Boolean(
    row.querySelector(
      'video, audio, [data-icon*="video" i], [data-icon*="play" i], [data-icon*="audio" i], [data-icon*="ptt" i], [data-icon*="document" i]'
    )
  );
};

const findLargeImg = (row) => {
  return Array.from(row.querySelectorAll('img[src^="blob:"], img[src^="data:image/"]')).find((im) => {
    const r = im.getBoundingClientRect();
    return r.width >= 80 && r.height >= 80;
  }) || null;
};

const findFullBlobImg = (row) => {
  return Array.from(row.querySelectorAll('img[src^="blob:"]')).find((im) => {
    const r = im.getBoundingClientRect();
    const nw = im.naturalWidth || 0;
    const nh = im.naturalHeight || 0;
    return r.width >= 80 && r.height >= 80 && Math.max(nw, nh) >= 200;
  }) || null;
};

const toClickableInRow = (el, row) => {
  const btn = el.closest('button, [role="button"]');
  return btn && row.contains(btn) ? btn : el;
};

const findDownloadOverlay = (row) => {
  const pickFirstVisible = (candidates, ignoreQuoted) => {
    for (const el of candidates) {
      if (ignoreQuoted && isInsideQuoted(el, row)) continue;
      const target = toClickableInRow(el, row);
      if (isVisibleEl(target)) return target;
    }
    return null;
  };

  for (const ignoreQuoted of [true, false]) {
    const byIcon = pickFirstVisible(
      Array.from(row.querySelectorAll('[data-icon*="download" i]')),
      ignoreQuoted
    );
    if (byIcon) return byIcon;

    const byLabel = pickFirstVisible(
      Array.from(row.querySelectorAll('[aria-label*="Descargar" i], [aria-label*="Download" i]')),
      ignoreQuoted
    );
    if (byLabel) return byLabel;

    const bySvgTitle = pickFirstVisible(
      Array.from(row.querySelectorAll('svg title'))
        .filter((t) => /download|descargar/i.test(t.textContent || ''))
        .map((t) => t.closest('svg') || t),
      ignoreQuoted
    );
    if (bySvgTitle) return bySvgTitle;

    const sizeRegex = /\\b\\d+(?:[.,]\\d+)?\\s*(?:kB|KB|MB)\\b/i;
    const bySize = pickFirstVisible(
      Array.from(row.querySelectorAll('button, [role="button"], span, div')).filter((el) => {
        const txt = (el.innerText || '').trim();
        return txt.length > 0 && txt.length <= 32 && sizeRegex.test(txt);
      }),
      ignoreQuoted
    );
    if (bySize) return bySize;
  }
  return null;
};
"""

_EXTRACT_INCOMING_IMAGES_JS = (
    "(includeOutgoing) => {\n"
    + _SHARED_DOM_HELPERS_JS
    + """
  const main = getMainRoot();
  const cRect = main ? main.getBoundingClientRect() : null;
  const rows = collectMessageRows(Boolean(includeOutgoing));
  const results = [];
  const seenIds = new Set();

  for (let i = 0; i < rows.length; i++) {
    const row = rows[i];
    if (hasNonImageMedia(row)) continue;

    const dlOverlay = findDownloadOverlay(row);
    const largeImg = findLargeImg(row);
    const fullBlob = dlOverlay ? null : findFullBlobImg(row);
    const hasPendingThumb = !fullBlob && Boolean(dlOverlay || largeImg);

    if (!fullBlob && !hasPendingThumb) continue;

    const msgId = resolveMsgId(row);
    if (!msgId || seenIds.has(msgId)) continue;
    seenIds.add(msgId);

    const isOut = isOutgoingRow(row, cRect);
    const preHolder = row.querySelector('[data-pre-plain-text]');
    let preText = preHolder ? preHolder.getAttribute('data-pre-plain-text') : '';
    if (!preText) {
      const authorEl = row.querySelector('span[dir="auto"][aria-label], span._ahxt, span[color]');
      if (authorEl) preText = authorEl.textContent.trim();
    }
    if (isOut && !preText) {
      preText = 'Tú';
    }

    const textEls = Array.from(row.querySelectorAll('span.selectable-text'));
    let caption = textEls.map(el => el.innerText.trim()).filter(Boolean).join(' ');

    // Si el texto vino en el mensaje inmediatamente siguiente del mismo remitente, adjuntarlo
    if (!caption && i + 1 < rows.length) {
      const nextRow = rows[i + 1];
      const nextBigImg = Array.from(nextRow.querySelectorAll('img[src^="blob:"], img[src^="data:image/"]'))
        .some(im => { const r = im.getBoundingClientRect(); return r.width >= 80 && r.height >= 80; });
      if (!nextBigImg && isOutgoingRow(nextRow, cRect) === isOut) {
        const nextPre = nextRow.querySelector('[data-pre-plain-text]')?.getAttribute('data-pre-plain-text') || '';
        const senderA = preText.replace(/^\\[.*?\\]\\s*/, '').trim();
        const senderB = nextPre.replace(/^\\[.*?\\]\\s*/, '').trim();
        if (!senderA || !senderB || senderA === senderB) {
          const nextTexts = Array.from(nextRow.querySelectorAll('span.selectable-text'))
            .map(el => el.innerText.trim()).filter(Boolean);
          if (nextTexts.length) {
            const joined = nextTexts.join(' ');
            if (!/^(?:✅|❌|⚠️|\\*\\([0-9]+\\/)/.test(joined)) {
              caption = joined;
            }
          }
        }
      }
    }

    results.push({
      msgId,
      imgSrc: fullBlob ? fullBlob.getAttribute('src') : null,
      needsDownload: !fullBlob,
      preText,
      caption
    });
  }
  return results;
}
"""
)

_MARK_DOWNLOAD_TARGET_JS = (
    "(msgId) => {\n"
    + _SHARED_DOM_HELPERS_JS
    + """
  for (const prev of document.querySelectorAll('[data-bot-dl-target="1"]')) {
    prev.removeAttribute('data-bot-dl-target');
  }
  const row = findRowByMsgId(msgId);
  if (!row) return { found: false };

  row.scrollIntoView({ block: 'center', behavior: 'instant' });
  const dlEl = findDownloadOverlay(row);
  const largeImg = findLargeImg(row);
  const target = dlEl || largeImg;
  if (!target) return { found: false };

  target.setAttribute('data-bot-dl-target', '1');
  const tr = target.getBoundingClientRect();
  const cx = tr.width > 0 ? tr.left + tr.width / 2 : 0;
  const cy = tr.height > 0 ? tr.top + tr.height / 2 : 0;

  let imgCx = 0;
  let imgCy = 0;
  if (largeImg) {
    const ir = largeImg.getBoundingClientRect();
    if (ir.width > 0 && ir.height > 0) {
      imgCx = ir.left + ir.width / 2;
      imgCy = ir.top + ir.height / 2;
    }
  }

  const icons = Array.from(row.querySelectorAll('[data-icon]'))
    .map(el => el.getAttribute('data-icon'))
    .filter(Boolean)
    .slice(0, 6);
  const buttons = Array.from(row.querySelectorAll('button, [role="button"]'))
    .map(el => (el.getAttribute('aria-label') || el.innerText || '').trim())
    .filter(Boolean)
    .slice(0, 6);

  return {
    found: true,
    kind: dlEl ? 'overlay' : 'image',
    cx,
    cy,
    imgCx,
    imgCy,
    icons,
    buttons
  };
}
"""
)

_GET_READY_BLOB_JS = (
    "(msgId) => {\n"
    + _SHARED_DOM_HELPERS_JS
    + """
  const row = findRowByMsgId(msgId);
  if (!row) return null;
  if (findDownloadOverlay(row)) return null;
  const fullBlob = findFullBlobImg(row);
  return fullBlob ? fullBlob.getAttribute('src') : null;
}
"""
)

_GET_HEADER_JS = "() => {\n" + _SHARED_DOM_HELPERS_JS + "\n  return getHeaderTitle();\n}"

_GET_LIGHTBOX_BLOB_JS = """
() => {
  const imgs = Array.from(document.querySelectorAll('img[src^="blob:"]'));
  let bestSrc = null;
  let bestArea = 0;
  for (const im of imgs) {
    if (im.closest('#pane-side') || im.closest('#main')) continue;
    const r = im.getBoundingClientRect();
    const nw = im.naturalWidth || 0;
    const nh = im.naturalHeight || 0;
    if (r.width >= 250 && r.height >= 250 && Math.max(nw, nh) >= 350) {
      const area = nw * nh;
      if (area > bestArea) {
        bestArea = area;
        bestSrc = im.getAttribute('src');
      }
    }
  }
  return bestSrc;
}
"""

_EXTRACT_ALL_INCOMING_IDS_JS = (
    "(includeOutgoing) => {\n"
    + _SHARED_DOM_HELPERS_JS
    + """
  const rows = collectMessageRows(Boolean(includeOutgoing));
  const seen = new Set();
  const ids = [];
  for (const row of rows) {
    const id = resolveMsgId(row);
    if (id && !seen.has(id)) {
      seen.add(id);
      ids.push(id);
    }
  }
  return ids;
}
"""
)

_DIAGNOSE_MAIN_JS = (
    "() => {\n"
    + _SHARED_DOM_HELPERS_JS
    + """
  const mainEl = document.querySelector('#main');
  const scope = getMainRoot();
  const bigImgs = Array.from(scope.querySelectorAll('img[src^="blob:"], img[src^="data:image/"]'))
    .filter(im => { const r = im.getBoundingClientRect(); return r.width >= 80 && r.height >= 80; }).length;
  return {
    hasMain: Boolean(mainEl),
    headerTitle: getHeaderTitle(),
    rowCount: scope.querySelectorAll('[role="row"]').length,
    dataIdCount: scope.querySelectorAll('[data-id]').length,
    messageInCount: scope.querySelectorAll('div.message-in').length,
    blobImgCount: bigImgs
  };
}
"""
)

_MARK_GROUP_JS = """
(targetName) => {
  for (const prev of document.querySelectorAll('[data-bot-group-target="1"]')) {
    prev.removeAttribute('data-bot-group-target');
  }
  const norm = (s) => (s || '')
    .normalize('NFD')
    .replace(/[\\u0300-\\u036f]/g, '')
    .replace(/\\u00a0/g, ' ')
    .replace(/\\s+/g, ' ')
    .trim()
    .toLowerCase();

  const pane = document.querySelector('#pane-side');
  if (!pane) return { found: false, matched: null, visible: [] };

  const target = norm(targetName);
  const els = Array.from(pane.querySelectorAll('span[title], div[role="listitem"] span[dir="auto"], div[role="row"] span[dir="auto"]'));
  const visible = [];
  const seenVis = new Set();

  for (const el of els) {
    const raw = (el.getAttribute('title') || el.textContent || '').trim();
    if (!raw) continue;
    const n = norm(raw);
    if (el.hasAttribute('title') && !seenVis.has(raw) && visible.length < 15) {
      seenVis.add(raw);
      visible.push(raw);
    }
    if (n === target) {
      const row = el.closest('[role="listitem"], [role="row"]') || el;
      row.scrollIntoView({ block: 'center', behavior: 'instant' });
      row.setAttribute('data-bot-group-target', '1');
      return { found: true, matched: raw, visible };
    }
  }
  return { found: false, matched: null, visible };
}
"""

_MARK_PHONE_CHAT_JS = """
({ phone, forbidden }) => {
  for (const prev of document.querySelectorAll('[data-bot-phone-target="1"]')) {
    prev.removeAttribute('data-bot-phone-target');
  }
  const norm = (s) => (s || '')
    .normalize('NFD')
    .replace(/[\\u0300-\\u036f]/g, '')
    .replace(/\\u00a0/g, ' ')
    .replace(/\\s+/g, ' ')
    .trim()
    .toLowerCase();
  const isVis = (el) => {
    if (!el) return false;
    const r = el.getBoundingClientRect();
    return r.width > 0 && r.height > 0;
  };

  const forbiddenSet = new Set((forbidden || []).map(norm));
  const last10 = (phone || '').replace(/\\D/g, '').slice(-10);
  if (!last10) return { found: false, matched: null };

  // 1. Buscar botón directo "Chatear" / "Chat" cuando el número no está en contactos
  for (const btn of document.querySelectorAll('button, [role="button"]')) {
    if (!isVis(btn)) continue;
    const br = btn.getBoundingClientRect();
    if (br.left > 520) continue;
    const txt = norm(btn.innerText || btn.getAttribute('aria-label') || '');
    if (txt === 'chatear' || txt === 'chat' || txt === 'iniciar chat') {
      btn.setAttribute('data-bot-phone-target', '1');
      return { found: true, matched: txt };
    }
  }

  // 2. Buscar fila visible cuyo título/texto contenga los últimos 10 dígitos
  const roots = [document.querySelector('#pane-side'), document.querySelector('#app')].filter(Boolean);
  for (const root of roots) {
    const items = Array.from(root.querySelectorAll('div[role="listitem"], div[role="row"], button, [role="button"]'));
    for (const item of items) {
      if (!isVis(item)) continue;
      const r = item.getBoundingClientRect();
      if (r.left > 520 || r.height > 120) continue;
      const rawTitle = item.querySelector('span[title]')?.getAttribute('title') || item.innerText || '';
      const nTitle = norm(rawTitle);
      if (!nTitle || forbiddenSet.has(nTitle)) continue;
      const digits = rawTitle.replace(/\\D/g, '');
      if (digits.includes(last10)) {
        const target = item.closest('[role="listitem"], [role="row"]') || item;
        target.scrollIntoView({ block: 'center', behavior: 'instant' });
        target.setAttribute('data-bot-phone-target', '1');
        return { found: true, matched: rawTitle.trim().slice(0, 80) };
      }
    }
  }

  return { found: false, matched: null };
}
"""

_GET_QUOTE_STATE_JS = (
    "() => {\n"
    + _SHARED_DOM_HELPERS_JS
    + """
  const main = getMainRoot();
  const footer = (main ? main.querySelector('footer') : null) || document.querySelector('#main footer') || document.querySelector('footer');
  const footerHeight = footer ? footer.getBoundingClientRect().height : 0;

  let hasCloseBtn = false;
  const searchScope = footer || main || document;
  const closeSelector = '[aria-label*="Cerrar" i], [aria-label*="Cancel" i], [aria-label*="Cancelar" i], [data-icon="x"], [data-icon*="close" i]';
  for (const el of searchScope.querySelectorAll(closeSelector)) {
    const target = el.closest('button, [role="button"]') || el;
    if (!isVisibleEl(target)) continue;
    const r = target.getBoundingClientRect();
    if (footer || r.top >= window.innerHeight - 300) {
      hasCloseBtn = true;
      break;
    }
  }

  if (!hasCloseBtn) {
    for (const t of searchScope.querySelectorAll('svg title')) {
      const txt = (t.textContent || '').trim();
      if (!/^(?:x|close|cerrar|cancel)$/i.test(txt)) continue;
      const svg = t.closest('svg');
      const target = (svg ? svg.closest('button, [role="button"]') : null) || svg;
      if (!isVisibleEl(target)) continue;
      const r = target.getBoundingClientRect();
      if (footer || r.top >= window.innerHeight - 300) {
        hasCloseBtn = true;
        break;
      }
    }
  }

  return { footerHeight, hasCloseBtn };
}
"""
)

_PREPARE_QUOTE_TARGETS_JS = (
    "(msgId) => {\n"
    + _SHARED_DOM_HELPERS_JS
    + """
  const row = findRowByMsgId(msgId);
  if (!row) return { found: false };

  row.scrollIntoView({ block: 'center', behavior: 'instant' });
  const main = getMainRoot();
  const mainRect = main ? main.getBoundingClientRect() : { left: 0, right: window.innerWidth };
  const isOut = isOutgoingRow(row, mainRect);
  const bubble = row.querySelector('.message-in, .message-out, [data-pre-plain-text]') || row;
  const bRect = bubble.getBoundingClientRect();

  const hoverX = bRect.right - Math.min(24, bRect.width * 0.15);
  const hoverY = bRect.top + Math.min(22, bRect.height * 0.2);

  let rclickX = bRect.left + Math.min(40, bRect.width * 0.25);
  let rclickY = bRect.top + Math.min(18, bRect.height * 0.15);
  const captionEl = row.querySelector('span.selectable-text');
  if (isVisibleEl(captionEl)) {
    const cr = captionEl.getBoundingClientRect();
    rclickX = cr.left + cr.width / 2;
    rclickY = cr.top + cr.height / 2;
  }

  let dblX = 0;
  let dblY = bRect.top + Math.min(40, bRect.height / 2);
  let canDbl = false;
  if (isOut) {
    const spaceLeft = bRect.left - mainRect.left;
    if (spaceLeft >= 50) {
      dblX = Math.max(mainRect.left + 30, bRect.left - 110);
      canDbl = true;
    }
  } else {
    const spaceRight = mainRect.right - bRect.right;
    if (spaceRight >= 50) {
      dblX = Math.min(mainRect.right - 30, bRect.right + 110);
      canDbl = true;
    }
  }

  return { found: true, hoverX, hoverY, rclickX, rclickY, dblX, dblY, canDbl };
}
"""
)

_MARK_CONTEXT_MENU_BTN_JS = (
    "(msgId) => {\n"
    + _SHARED_DOM_HELPERS_JS
    + """
  for (const prev of document.querySelectorAll('[data-bot-menu-btn="1"]')) {
    prev.removeAttribute('data-bot-menu-btn');
  }
  const row = findRowByMsgId(msgId);
  if (!row) return false;

  const tryList = [
    Array.from(row.querySelectorAll('[data-icon*="down" i], [data-icon*="chevron" i]')),
    Array.from(row.querySelectorAll('[aria-label*="Menú" i], [aria-label*="Menu" i], [aria-label*="Opciones" i], [aria-label*="Options" i]')),
    Array.from(row.querySelectorAll('svg title'))
      .filter((t) => /down|chevron|menu|context/i.test(t.textContent || ''))
      .map((t) => t.closest('svg') || t),
  ];

  for (const list of tryList) {
    for (const el of list) {
      const target = toClickableInRow(el, row);
      if (isVisibleEl(target)) {
        target.setAttribute('data-bot-menu-btn', '1');
        return true;
      }
    }
  }
  return false;
}
"""
)

_MARK_REPLY_OPTION_JS = """
() => {
  for (const prev of document.querySelectorAll('[data-bot-reply-item="1"]')) {
    prev.removeAttribute('data-bot-reply-item');
  }
  const norm = (s) => (s || '').replace(/\\s+/g, ' ').trim().toLowerCase();
  const isVis = (el) => {
    if (!el) return false;
    const r = el.getBoundingClientRect();
    return r.width > 0 && r.height > 0;
  };

  // Primero buscar por aria-label exacto
  for (const el of document.querySelectorAll('[aria-label="Responder" i], [aria-label="Reply" i]')) {
    const clickable = el.closest('[role="menuitem"], li, button, [role="button"]') || el;
    const lbl = norm(clickable.getAttribute('aria-label') || clickable.innerText || '');
    if (isVis(clickable) && (lbl === 'responder' || lbl === 'reply')) {
      clickable.setAttribute('data-bot-reply-item', '1');
      return { found: true, text: lbl };
    }
  }

  // Luego buscar elemento más específico cuyo texto normalizado sea exactamente "responder" o "reply"
  const candidates = Array.from(document.querySelectorAll('[role="menuitem"], li, button, [role="button"], div, span'));
  for (const el of candidates) {
    if (!isVis(el)) continue;
    const raw = norm(el.innerText || '');
    if (raw !== 'responder' && raw !== 'reply') continue;
    const clickable = el.closest('[role="menuitem"], li, button, [role="button"]') || el;
    const clickableText = norm(clickable.innerText || '');
    if (isVis(clickable) && (clickableText === 'responder' || clickableText === 'reply')) {
      clickable.setAttribute('data-bot-reply-item', '1');
      return { found: true, text: clickableText };
    }
  }

  const menuItems = [];
  const seen = new Set();
  for (const el of document.querySelectorAll('[role="menuitem"], li')) {
    if (!isVis(el) || el.closest('#main')) continue;
    const txt = (el.innerText || '').replace(/\\s+/g, ' ').trim();
    if (txt && txt.length <= 45 && !seen.has(txt)) {
      seen.add(txt);
      menuItems.push(txt);
      if (menuItems.length >= 8) break;
    }
  }
  return { found: false, menuItems };
}
"""

_MARK_LIGHTBOX_CLOSE_JS = """
() => {
  for (const prev of document.querySelectorAll('[data-bot-lb-close="1"]')) {
    prev.removeAttribute('data-bot-lb-close');
  }
  const isVis = (el) => {
    if (!el) return false;
    const r = el.getBoundingClientRect();
    return r.width > 0 && r.height > 0;
  };
  const markIfValid = (el) => {
    const target = el.closest('button, [role="button"]') || el;
    if (!isVis(target)) return false;
    if (target.closest('#main') || target.closest('#pane-side')) return false;
    target.setAttribute('data-bot-lb-close', '1');
    return true;
  };

  const sel = '[data-icon="x-viewer"], [data-icon*="close" i], [aria-label="Cerrar" i], [aria-label="Close" i]';
  for (const el of document.querySelectorAll(sel)) {
    if (markIfValid(el)) return true;
  }
  for (const t of document.querySelectorAll('svg title')) {
    const txt = (t.textContent || '').trim();
    if (/^(?:x|close|cerrar|x-viewer)$/i.test(txt)) {
      const svg = t.closest('svg');
      if (svg && markIfValid(svg)) return true;
    }
  }
  return false;
}
"""


def _safe_filename(msg_id: str) -> str:
    return re.sub(r"[^a-zA-Z0-9._-]", "_", msg_id)[:80]


def _parse_sender(pre_text: str) -> str:
    cleaned = re.sub(r"^\[.*?\]\s*", "", pre_text or "").strip()
    return cleaned.rstrip(":").strip() or "Desconocido"


def _clear_sidebar_search(page: Page) -> None:
    clear_btn = page.locator(
        '#side button[aria-label*="Cancelar"], #side button[aria-label*="Cancel"], #side button[aria-label*="Volver"]'
    ).first
    if clear_btn.count() > 0:
        clear_btn.click()
        page.wait_for_timeout(300)
        return
    search_box = page.locator('#side div[contenteditable="true"][data-tab="3"], #side div[contenteditable="true"]').first
    if search_box.count() > 0:
        search_box.click()
        page.keyboard.press("Control+A")
        page.keyboard.press("Backspace")
        page.keyboard.press("Escape")
        page.wait_for_timeout(300)


def _wait_chat_messages_ready(page: Page) -> None:
    try:
        page.wait_for_selector(
            '#main div.message-in, #main div.message-out, #main [data-id], #main [role="row"]',
            timeout=3500,
        )
    except Exception:
        pass
    page.wait_for_timeout(450)


def _click_marked_group(page: Page) -> bool:
    target = page.locator('[data-bot-group-target="1"]').first
    if target.count() == 0:
        return False
    target.click(force=True)
    _wait_chat_messages_ready(page)
    return True


def _close_lightbox(page: Page) -> None:
    """Cierra el visor ampliado de fotos si está abierto (clic en Cerrar + Escape)."""
    for _ in range(2):
        has_close_btn = bool(page.evaluate(_MARK_LIGHTBOX_CLOSE_JS))
        has_lb_img = bool(page.evaluate(_GET_LIGHTBOX_BLOB_JS))
        if not has_close_btn and not has_lb_img:
            break
        if has_close_btn:
            try:
                btn = page.locator('[data-bot-lb-close="1"]').first
                if btn.count() > 0:
                    btn.click(force=True, timeout=1500)
            except Exception:
                pass
        try:
            page.keyboard.press("Escape")
        except Exception:
            pass
        page.wait_for_timeout(250)


def _open_group(page: Page, group_name: str) -> bool:
    """Abre el grupo en WhatsApp Web usando clic real de Playwright y tolerando tildes/espacios."""
    _close_lightbox(page)

    if _verify_active_header(page, group_name):
        return True

    res = page.evaluate(_MARK_GROUP_JS, group_name)
    if res.get("found") and _click_marked_group(page):
        return True

    search_box = page.locator('#side div[contenteditable="true"][data-tab="3"]').first
    if search_box.count() == 0:
        search_box = page.locator('#side div[contenteditable="true"]').first
    if search_box.count() == 0:
        logger.warning("No se encontró buscador lateral; chats visibles: %s", res.get("visible", []))
        return False

    search_box.click()
    page.keyboard.press("Control+A")
    page.keyboard.press("Backspace")
    page.keyboard.insert_text(group_name)
    page.wait_for_timeout(1200)

    res2 = page.evaluate(_MARK_GROUP_JS, group_name)
    clicked = bool(res2.get("found")) and _click_marked_group(page)
    _clear_sidebar_search(page)
    if clicked:
        return True

    logger.warning(
        "No se encontró el grupo '%s'. Chats visibles en barra lateral: %s",
        group_name,
        res2.get("visible") or res.get("visible") or [],
    )
    return False


def _is_quote_active(before: dict, after: dict) -> bool:
    if after.get("hasCloseBtn") and not before.get("hasCloseBtn"):
        return True
    return (after.get("footerHeight", 0) - before.get("footerHeight", 0)) >= 35


def _reply_quoting_message(page: Page, msg_id: str, reply_text: str) -> bool:
    """Cita el mensaje original en el grupo verificando la barra de respuesta antes de enviar."""
    _close_lightbox(page)
    before_state = page.evaluate(_GET_QUOTE_STATE_JS) or {"footerHeight": 0, "hasCloseBtn": False}
    targets = page.evaluate(_PREPARE_QUOTE_TARGETS_JS, msg_id) or {"found": False}
    quoted = False
    last_menu_items: list[str] = []

    if targets.get("found"):
        # Estrategia 1: hover sobre la burbuja + clic en chevron ⌄ + clic exacto en "Responder"/"Reply"
        try:
            page.mouse.move(targets["hoverX"], targets["hoverY"])
            page.wait_for_timeout(350)
            if page.evaluate(_MARK_CONTEXT_MENU_BTN_JS, msg_id):
                page.locator('[data-bot-menu-btn="1"]').first.click(force=True, timeout=1500)
                page.wait_for_timeout(300)
                opt = page.evaluate(_MARK_REPLY_OPTION_JS) or {}
                if opt.get("found"):
                    page.locator('[data-bot-reply-item="1"]').first.click(force=True, timeout=1500)
                    page.wait_for_timeout(250)
                    after_state = page.evaluate(_GET_QUOTE_STATE_JS) or {}
                    quoted = _is_quote_active(before_state, after_state)
                else:
                    last_menu_items = opt.get("menuItems") or last_menu_items
        except Exception as exc:
            logger.debug("Estrategia 1 de cita falló para %s: %s", msg_id, exc)

        # Estrategia 2: clic derecho en cabecera/caption de la burbuja + clic exacto en "Responder"/"Reply"
        if not quoted:
            try:
                page.keyboard.press("Escape")
                page.wait_for_timeout(150)
                page.mouse.click(targets["rclickX"], targets["rclickY"], button="right")
                page.wait_for_timeout(300)
                opt = page.evaluate(_MARK_REPLY_OPTION_JS) or {}
                if opt.get("found"):
                    page.locator('[data-bot-reply-item="1"]').first.click(force=True, timeout=1500)
                    page.wait_for_timeout(250)
                    after_state = page.evaluate(_GET_QUOTE_STATE_JS) or {}
                    quoted = _is_quote_active(before_state, after_state)
                else:
                    last_menu_items = opt.get("menuItems") or last_menu_items
            except Exception as exc:
                logger.debug("Estrategia 2 de cita falló para %s: %s", msg_id, exc)

        # Estrategia 3: doble clic en espacio libre de la misma fila
        if not quoted and targets.get("canDbl"):
            try:
                page.keyboard.press("Escape")
                page.wait_for_timeout(150)
                page.mouse.dblclick(targets["dblX"], targets["dblY"])
                page.wait_for_timeout(300)
                after_state = page.evaluate(_GET_QUOTE_STATE_JS) or {}
                quoted = _is_quote_active(before_state, after_state)
            except Exception as exc:
                logger.debug("Estrategia 3 de cita falló para %s: %s", msg_id, exc)

    if quoted:
        logger.info("Cita activada correctamente para msg=%s; enviando respuesta.", msg_id)
    else:
        try:
            page.keyboard.press("Escape")
            page.wait_for_timeout(120)
        except Exception:
            pass
        logger.warning("No se pudo activar la cita para msg=%s (menú=%s); enviando respuesta directa.", msg_id, last_menu_items)

    return _type_and_send_composer(page, reply_text)


def _type_and_send_composer(page: Page, text: str) -> bool:
    """Escribe un mensaje multilínea en la caja activa de WhatsApp Web y lo envía con Enter."""
    composer = page.locator('#main footer div[contenteditable="true"], footer div[contenteditable="true"]').last
    if composer.count() == 0:
        return False

    composer.click()
    lines = text.splitlines()
    for idx, line in enumerate(lines):
        if line:
            page.keyboard.insert_text(line)
        if idx < len(lines) - 1:
            page.keyboard.press("Shift+Enter")
    page.keyboard.press("Enter")
    page.wait_for_timeout(400)

    try:
        if composer.inner_text().strip():
            send_btn = page.locator(
                '#main footer button[aria-label="Enviar"], '
                '#main footer button[aria-label="Send"], '
                '#main footer [data-icon*="send" i]'
            ).last
            if send_btn.count() > 0:
                send_btn.click(force=True, timeout=1500)
            else:
                composer.click()
                page.keyboard.press("Enter")
    except Exception:
        pass

    page.wait_for_timeout(1500)
    return True


def _send_direct_message_to_phone(
    page: Page,
    phone_digits: str,
    message_text: str,
    forbidden_titles: set[str],
) -> bool:
    """Abre un chat privado con `phone_digits` (buscador, nuevo chat o `/send?phone=`) y envía la alerta."""
    forbidden_norm = {_norm_title(t) for t in forbidden_titles if t}

    def is_safe_private_chat() -> bool:
        header = page.evaluate(_GET_HEADER_JS) or ""
        norm_h = _norm_title(header)
        return bool(norm_h) and (norm_h not in forbidden_norm)

    arg = {"phone": phone_digits, "forbidden": list(forbidden_norm)}
    last10 = phone_digits[-10:]

    # Estrategia 1: buscar el número en la barra lateral sin recargar la página
    search_box = page.locator('#side div[contenteditable="true"][data-tab="3"], #side div[contenteditable="true"]').first
    if search_box.count() > 0:
        try:
            search_box.click()
            page.keyboard.press("Control+A")
            page.keyboard.press("Backspace")
            page.keyboard.insert_text(last10)
            page.wait_for_timeout(1200)
            res = page.evaluate(_MARK_PHONE_CHAT_JS, arg) or {}
            if res.get("found"):
                page.locator('[data-bot-phone-target="1"]').first.click(force=True, timeout=2000)
                page.wait_for_timeout(600)
                _clear_sidebar_search(page)
                if is_safe_private_chat():
                    return _type_and_send_composer(page, message_text)
            else:
                _clear_sidebar_search(page)
        except Exception as exc:
            logger.debug("Estrategia 1 alerta privada falló para +%s: %s", phone_digits, exc)
            try:
                _clear_sidebar_search(page)
            except Exception:
                pass

    # Estrategia 2: abrir cajón "Nuevo chat" (+), escribir el número y abrir el chat
    try:
        new_chat_btn = page.locator(
            '#side [data-icon*="new-chat" i], #side [aria-label*="Nuevo chat" i], '
            '#side [aria-label*="New chat" i], header [aria-label*="Nuevo chat" i], header [aria-label*="New chat" i]'
        ).first
        if new_chat_btn.count() > 0:
            new_chat_btn.click(force=True, timeout=2000)
            page.wait_for_timeout(500)
            drawer_input = page.locator('div[contenteditable="true"]').first
            if drawer_input.count() > 0:
                drawer_input.click()
                page.keyboard.press("Control+A")
                page.keyboard.press("Backspace")
                page.keyboard.insert_text(phone_digits)
                page.wait_for_timeout(1500)
                res2 = page.evaluate(_MARK_PHONE_CHAT_JS, arg) or {}
                if res2.get("found"):
                    page.locator('[data-bot-phone-target="1"]').first.click(force=True, timeout=2000)
                    page.wait_for_timeout(600)
                    if is_safe_private_chat():
                        return _type_and_send_composer(page, message_text)
            page.keyboard.press("Escape")
            page.wait_for_timeout(300)
    except Exception as exc:
        logger.debug("Estrategia 2 alerta privada falló para +%s: %s", phone_digits, exc)

    # Estrategia 3: respaldo directo vía URL wa.me / web.whatsapp.com/send?phone=
    try:
        page.goto(f"https://web.whatsapp.com/send?phone={phone_digits}", wait_until="domcontentloaded")
        page.wait_for_selector('#main footer div[contenteditable="true"], footer div[contenteditable="true"]', timeout=25_000)
        page.wait_for_timeout(500)
        if is_safe_private_chat():
            sent = _type_and_send_composer(page, message_text)
            page.wait_for_timeout(800)
            return sent
    except Exception as exc:
        logger.warning("No se pudo abrir chat privado con +%s (%s).", phone_digits, exc)

    return False


def _norm_title(text: str) -> str:
    nfd = unicodedata.normalize("NFD", (text or "").replace("\u00a0", " "))
    stripped = "".join(ch for ch in nfd if unicodedata.category(ch) != "Mn")
    return " ".join(stripped.split()).strip().lower()


def _verify_active_header(page: Page, expected_group_name: str) -> bool:
    header = page.evaluate(_GET_HEADER_JS) or ""
    return _norm_title(header) == _norm_title(expected_group_name)


def _fetch_full_res_image(page: Page, msg_id: str, fallback_blob_src: str) -> tuple[bytes, str] | None:
    """Obtiene la imagen en resolución completa leyendo primero el blob directo sin abrir el visor."""
    # 1. Intentar leer directamente el blob ya descargado (evita abrir el visor si ya viene nítida)
    try:
        img_data = page.evaluate(_FETCH_IMAGE_B64_JS, fallback_blob_src)
        raw_bytes = base64.b64decode(img_data["base64"])
        with Image.open(io.BytesIO(raw_bytes)) as im:
            w, h = im.size
        if max(w, h) >= 450:
            ext = "png" if "png" in img_data.get("mime", "") else "jpg"
            return (raw_bytes, ext)
    except Exception as exc:
        logger.debug("Lectura directa de blob falló para %s (%s); intentando visor ampliado.", msg_id, exc)

    # 2. Solo si era pequeña o falló el blob directo, abrir el visor ampliado y cerrarlo siempre al final
    target_src = fallback_blob_src
    msg_el = page.locator(f'[data-bot-msg-id="{msg_id}"], [data-id="{msg_id}"]').first
    if msg_el.count() > 0:
        try:
            thumb_img = msg_el.locator('img[src^="blob:"]').first
            if thumb_img.count() > 0:
                thumb_img.click(timeout=2000)
                for _ in range(5):
                    page.wait_for_timeout(200)
                    lightbox_src = page.evaluate(_GET_LIGHTBOX_BLOB_JS)
                    if lightbox_src:
                        target_src = lightbox_src
                        break
        except Exception as exc:
            logger.debug("No se pudo abrir visor ampliado para %s: %s", msg_id, exc)

    try:
        img_data = page.evaluate(_FETCH_IMAGE_B64_JS, target_src)
        raw_bytes = base64.b64decode(img_data["base64"])
    finally:
        _close_lightbox(page)

    try:
        with Image.open(io.BytesIO(raw_bytes)) as im:
            w, h = im.size
        if max(w, h) < 250:
            logger.warning("Imagen descartada por baja resolución (%dx%d) en msg=%s; se reintentará.", w, h, msg_id)
            return None
    except Exception as exc:
        logger.warning("Imagen inválida en msg=%s: %s", msg_id, exc)
        return None

    ext = "png" if "png" in img_data.get("mime", "") else "jpg"
    return (raw_bytes, ext)


def _trigger_media_download(page: Page, msg_id: str, group_name: str, wait_ms: int = 6000) -> str | None:
    """Hace clic en el overlay/miniatura de descarga y espera a que cargue el blob en resolución completa."""
    info = page.evaluate(_MARK_DOWNLOAD_TARGET_JS, msg_id)
    if not info or not info.get("found"):
        logger.info("No se encontró botón de descarga para msg=%s en '%s'; se reintentará.", msg_id, group_name)
        return None

    logger.info(
        "Intentando descargar foto para msg=%s en '%s' (target=%s, icons=%s, buttons=%s)...",
        msg_id,
        group_name,
        info.get("kind"),
        info.get("icons"),
        info.get("buttons"),
    )

    try:
        target = page.locator('[data-bot-dl-target="1"]').first
        if target.count() > 0:
            target.click(force=True, timeout=2000)
        elif info.get("cx") and info.get("cy"):
            page.mouse.click(info["cx"], info["cy"])
    except Exception:
        if info.get("cx") and info.get("cy"):
            page.mouse.click(info["cx"], info["cy"])

    steps = max(1, wait_ms // 250)
    for step in range(steps):
        page.wait_for_timeout(250)
        ready_src = page.evaluate(_GET_READY_BLOB_JS, msg_id)
        if ready_src:
            logger.info("Foto descargada automáticamente para msg=%s en '%s'.", msg_id, group_name)
            return ready_src
        if step == 6:
            click_x = info.get("imgCx") or info.get("cx")
            click_y = info.get("imgCy") or info.get("cy")
            if click_x and click_y:
                page.mouse.click(click_x, click_y)
        elif step == 12:
            page.evaluate(
                "() => { const el = document.querySelector('[data-bot-dl-target=\"1\"]'); if (el) el.click(); }"
            )

    logger.info(
        "Foto aún en descarga para msg=%s en '%s' (target=%s, icons=%s, buttons=%s); se reintentará en el próximo ciclo.",
        msg_id,
        group_name,
        info.get("kind"),
        info.get("icons"),
        info.get("buttons"),
    )
    return None


def run_whatsapp_loop(settings: Settings, processor: AnnulmentProcessor, process_last_n: int = 0) -> None:
    """Inicia WhatsApp Web y monitorea continuamente los grupos configurados."""
    if not settings.wa_groups:
        raise RuntimeError("No hay grupos configurados en .env (WA_GROUP_SERVIRED / WA_GROUP_MULTIRED).")

    settings.ensure_dirs()
    logger.info("Iniciando navegador para WhatsApp Web (perfil persistente en %s)...", settings.profile_dir)
    logger.info("Modo actual: %s", "DRY_RUN (simulación segura)" if settings.dry_run else "PRODUCCIÓN (anulaciones reales)")
    logger.info("Grupos monitoreados: %s", settings.wa_groups)
    logger.info("Procesar fotos propias (Tú): %s", "SÍ" if settings.wa_process_own_photos else "NO")
    if settings.wa_alert_phone:
        logger.info("Alertas de fallos por WhatsApp activas hacia: +%s", settings.wa_alert_phone)

    startup_ignored_ids: set[str] = set()
    bootstrapped_groups: set[str] = set()
    pending_queue: deque[QueuedPhoto] = deque()
    queued_ids: set[str] = set()
    pending_alerts: deque[tuple[str, str]] = deque()
    should_reply = (not settings.dry_run) or settings.wa_reply_in_dry_run

    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        try:
            context = p.chromium.launch_persistent_context(
                user_data_dir=str(settings.profile_dir),
                channel="chrome",
                headless=settings.wa_headless,
                args=["--disable-notifications"],
            )
        except Exception:
            context = p.chromium.launch_persistent_context(
                user_data_dir=str(settings.profile_dir),
                headless=settings.wa_headless,
                args=["--disable-notifications"],
            )

        page = context.pages[0] if context.pages else context.new_page()
        page.goto("https://web.whatsapp.com", wait_until="domcontentloaded")
        logger.info("Esperando inicio de sesión en WhatsApp Web (escanee el código QR si es la primera vez)...")
        page.wait_for_selector("#pane-side", timeout=180_000)
        logger.info("WhatsApp Web conectado correctamente.")

        try:
            while True:
                # Fase 1: Escanear ambos grupos, descargar y encolar todas las fotos nuevas (FIFO)
                for group_name, zona in settings.wa_groups.items():
                    try:
                        if not _open_group(page, group_name):
                            continue

                        if not _verify_active_header(page, group_name):
                            logger.warning("El chat activo no coincide con '%s'; omitiendo ciclo.", group_name)
                            continue

                        if group_name not in bootstrapped_groups:
                            existing_ids = page.evaluate(_EXTRACT_ALL_INCOMING_IDS_JS, settings.wa_process_own_photos)
                            bootstrapped_groups.add(group_name)
                            if process_last_n > 0:
                                existing_images = page.evaluate(_EXTRACT_INCOMING_IMAGES_JS, settings.wa_process_own_photos)
                                keep_ids = {item["msgId"] for item in existing_images[-process_last_n:]}
                                pending_keep = {mid for mid in keep_ids if not processor.storage.is_message_processed(mid)}
                                ignored_now = [mid for mid in existing_ids if mid not in pending_keep]
                                startup_ignored_ids.update(ignored_now)
                                logger.info(
                                    "Grupo '%s' (zona %s) inicializado; %d históricos omitidos, %d foto(s) pendiente(s) por revisar.",
                                    group_name,
                                    zona,
                                    len(ignored_now),
                                    len(pending_keep),
                                )
                                if len(existing_ids) == 0:
                                    diag = page.evaluate(_DIAGNOSE_MAIN_JS)
                                    logger.info("Diagnóstico DOM '%s': %s", group_name, diag)
                                if not pending_keep:
                                    continue
                            else:
                                startup_ignored_ids.update(existing_ids)
                                logger.info(
                                    "Grupo '%s' (zona %s) inicializado; %d mensajes históricos omitidos.",
                                    group_name,
                                    zona,
                                    len(existing_ids),
                                )
                                if len(existing_ids) == 0:
                                    diag = page.evaluate(_DIAGNOSE_MAIN_JS)
                                    logger.info("Diagnóstico DOM '%s': %s", group_name, diag)
                                continue

                        candidates = page.evaluate(_EXTRACT_INCOMING_IMAGES_JS, settings.wa_process_own_photos)
                        for item in candidates:
                            msg_id = item["msgId"]
                            if (
                                msg_id in startup_ignored_ids
                                or msg_id in queued_ids
                                or processor.storage.is_message_processed(msg_id)
                            ):
                                continue

                            img_src = item.get("imgSrc")
                            if item.get("needsDownload") or not img_src:
                                img_src = _trigger_media_download(page, msg_id, group_name)
                                if not img_src:
                                    continue

                            fetched = _fetch_full_res_image(page, msg_id, img_src)
                            if fetched is None:
                                continue
                            raw_bytes, ext = fetched

                            remitente = _parse_sender(item.get("preText", ""))
                            caption = item.get("caption", "")
                            foto_path = settings.fotos_dir / f"{_safe_filename(msg_id)}.{ext}"
                            foto_path.write_bytes(raw_bytes)

                            pending_queue.append(
                                QueuedPhoto(
                                    msg_id=msg_id,
                                    group_name=group_name,
                                    zona=zona,
                                    remitente=remitente,
                                    caption=caption,
                                    foto_path=foto_path,
                                )
                            )
                            queued_ids.add(msg_id)
                            logger.info(
                                "Foto encolada (#%d en cola) en '%s' de '%s' (msg=%s, texto='%s')",
                                len(pending_queue),
                                group_name,
                                remitente,
                                msg_id,
                                caption,
                            )
                    except Exception as exc:
                        logger.exception("Error escaneando grupo '%s': %s", group_name, exc)

                # Fase 2: Procesar estrictamente en orden FIFO una a una y responder en su grupo
                processed_any = False
                while pending_queue:
                    job = pending_queue.popleft()
                    processed_any = True
                    logger.info(
                        "Procesando foto en cola (restantes: %d) en '%s' de '%s' (msg=%s)...",
                        len(pending_queue),
                        job.group_name,
                        job.remitente,
                        job.msg_id,
                    )
                    try:
                        outcomes, reply_text = processor.process_message(
                            zona=job.zona,
                            grupo=job.group_name,
                            remitente=job.remitente,
                            texto_mensaje=job.caption,
                            foto_path=job.foto_path,
                            wa_message_id=job.msg_id,
                        )
                        for outcome in outcomes:
                            logger.info(
                                "Resultado [%s] serie=%s numero=%s codigo=%s detalle=%s",
                                outcome.estado,
                                outcome.serie,
                                outcome.numero,
                                outcome.codigo_generado,
                                outcome.detalle,
                            )

                        if reply_text:
                            if should_reply:
                                if _open_group(page, job.group_name) and _verify_active_header(page, job.group_name):
                                    sent = _reply_quoting_message(page, job.msg_id, reply_text)
                                    if not sent:
                                        logger.warning("No se pudo enviar respuesta en WhatsApp para msg=%s", job.msg_id)
                                else:
                                    logger.warning(
                                        "No se pudo activar grupo '%s' para responder msg=%s.",
                                        job.group_name,
                                        job.msg_id,
                                    )
                            else:
                                logger.info("Respuesta simulada (no enviada al grupo):\n%s", reply_text)

                        if settings.wa_alert_phone:
                            alert_text = format_alert_message(
                                outcomes,
                                grupo=job.group_name,
                                remitente=job.remitente,
                                texto_mensaje=job.caption,
                            )
                            if alert_text:
                                pending_alerts.append((job.msg_id, alert_text))
                    except Exception as exc:
                        logger.exception("Error procesando foto encolada msg=%s en '%s': %s", job.msg_id, job.group_name, exc)
                        startup_ignored_ids.add(job.msg_id)
                    finally:
                        queued_ids.discard(job.msg_id)

                # Fase 3: Enviar alertas privadas al final para no sacar el bot del grupo en plena ráfaga
                while pending_alerts:
                    alert_msg_id, alert_text = pending_alerts.popleft()
                    try:
                        if should_reply:
                            alert_ok = _send_direct_message_to_phone(
                                page,
                                settings.wa_alert_phone,
                                alert_text,
                                set(settings.wa_groups.keys()),
                            )
                            if alert_ok:
                                logger.info("Alerta de fallo enviada a +%s para msg=%s.", settings.wa_alert_phone, alert_msg_id)
                            else:
                                logger.warning(
                                    "No se pudo enviar alerta privada a +%s para msg=%s.",
                                    settings.wa_alert_phone,
                                    alert_msg_id,
                                )
                        else:
                            logger.info("Alerta simulada para +%s:\n%s", settings.wa_alert_phone, alert_text)
                    except Exception as exc:
                        logger.exception("Error enviando alerta privada para msg=%s: %s", alert_msg_id, exc)

                time.sleep(1.0 if processed_any else settings.wa_poll_seconds)
        except KeyboardInterrupt:
            logger.info("Bot detenido por el usuario.")
        finally:
            context.close()

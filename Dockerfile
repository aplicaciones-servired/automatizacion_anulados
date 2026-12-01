FROM node:22-bookworm-slim

ENV DEBIAN_FRONTEND=noninteractive \
    TZ=America/Bogota \
    PYTHONUNBUFFERED=1 \
    PYTHONUTF8=1 \
    PYTHONIOENCODING=utf-8 \
    PUPPETEER_SKIP_DOWNLOAD=true \
    PUPPETEER_SKIP_CHROMIUM_DOWNLOAD=true \
    CHROME_PATH=/usr/bin/chromium \
    WWEBJS_HEADLESS=true \
    PYTHON_BIN=/opt/venv/bin/python \
    ORACLE_CLIENT_DIR=/opt/oracle/instantclient \
    LD_LIBRARY_PATH=/opt/oracle/instantclient \
    DASHBOARD_HOST=0.0.0.0 \
    DASHBOARD_PORT=8080

RUN apt-get update && apt-get install -y --no-install-recommends \
    ca-certificates \
    chromium \
    curl \
    fonts-liberation \
    libaio1 \
    python3 \
    python3-pip \
    python3-venv \
    tzdata \
    unzip \
    && rm -rf /var/lib/apt/lists/*

# Oracle Instant Client Basic Lite (requerido por oracledb en modo thick para Oracle 11g)
RUN mkdir -p /opt/oracle \
    && curl -fsSL -o /tmp/instantclient.zip \
       https://download.oracle.com/otn_software/linux/instantclient/instantclient-basiclite-linuxx64.zip \
    && unzip -q /tmp/instantclient.zip -d /opt/oracle \
    && rm -f /tmp/instantclient.zip \
    && ln -s /opt/oracle/instantclient_* /opt/oracle/instantclient \
    && echo "/opt/oracle/instantclient" > /etc/ld.so.conf.d/oracle-instantclient.conf \
    && ldconfig

WORKDIR /app

COPY requirements-docker.txt ./
RUN python3 -m venv /opt/venv \
    && /opt/venv/bin/pip install --no-cache-dir --upgrade pip \
    && /opt/venv/bin/pip install --no-cache-dir -r requirements-docker.txt

COPY wa_bridge/package.json wa_bridge/package-lock.json ./wa_bridge/
RUN cd wa_bridge && npm ci --ignore-scripts

COPY src/ ./src/
COPY wa_bridge/ ./wa_bridge/
RUN cd wa_bridge && npm run build:web && npm prune --omit=dev
COPY catalogos/ ./catalogos/
COPY tests/ ./tests/
COPY docs/ ./docs/
COPY run_bot.py test_foto.py README.md ./

RUN mkdir -p /app/data/fotos /app/data/wwebjs_auth /app/logs

EXPOSE 8080

HEALTHCHECK --interval=30s --timeout=5s --start-period=25s --retries=3 \
    CMD curl -fsS http://127.0.0.1:8080/api/health || exit 1

CMD ["node", "wa_bridge/index.js"]

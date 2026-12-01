# Automatización de Anulados (WhatsApp → Oracle / MySQL)

Bot automatizado que monitorea los grupos de WhatsApp de **SERVIRED (`39628` — Jamundí)** y **MULTIRED (`39627` — Yumbo)**, lee uno o varios formularios desde cada foto usando **Gemini Vision**, consulta la información oficial en **Oracle (`BDMM028`)**, valida las reglas de negocio, registra la anulación e historial en **MySQL (`GAMBLE`)** y responde en el grupo citando la solicitud (enviando alertas privadas en caso de fallo).

---

## Inicio rápido

### 1. Modo principal recomendado (`whatsapp-web.js` + Panel Web + worker Python)
```powershell
node wa_bridge\index.js
```
Al arrancar imprime en consola la URL del **Panel Web en vivo** (por defecto `http://localhost:8080` y la IP del servidor), donde puedes:
- Escanear el **QR de WhatsApp** en SVG desde el navegador.
- Ver **métricas en vivo**, estado de la cola FIFO, logs en tiempo real, configuración y catálogo PDV.
- Buscar, filtrar, ver la foto original y exportar a CSV los **registros procesados**.

### 2. Despliegue en servidor Ubuntu con Docker
```bash
cp .env.example .env   # Ajusta tus credenciales, grupos y DASHBOARD_PASSWORD
docker compose up -d --build
docker compose logs -f
```
Luego abre en tu navegador `http://<IP_SERVIDOR_UBUNTU>:8080` para escanear el QR y monitorear el bot.

### 3. Modo de respaldo (Playwright Python)
```powershell
python run_bot.py
```

### 4. Pruebas seguras (`DRY_RUN`) y tests unitarios
```powershell
# Probar una foto individual en simulación
python test_foto.py --zona 39627 --foto ejemplos\ejemplo_mal_impreso.jpg --texto "se acabo el rollo"

# Ejecutar todas las pruebas unitarias
python -m unittest discover -s tests -v
```

---

## Estructura del proyecto

```text
automatizacion_anulados/
├── run_bot.py                      # Entrada alternativa (Playwright)
├── test_foto.py                    # CLI para pruebas puntuales
├── requirements.txt                # Dependencias Python (entorno local)
├── requirements-docker.txt         # Dependencias Python livianas para Docker
├── Dockerfile / docker-compose.yml # Despliegue contenerizado para Ubuntu
├── .env / .env.example             # Variables de configuración
├── docs/
│   └── MANUAL_BOT_ANULADOS.md      # Manual completo de usuario y arquitectura
├── wa_bridge/                      # Transporte WhatsApp Web + Panel Web en Node.js
│   ├── index.js                    # Cliente whatsapp-web.js + cola FIFO
│   ├── dashboard.js                # Servidor HTTP + SSE del panel web
│   ├── public/index.html           # Interfaz web (QR, métricas, registros, logs)
│   └── package.json                # Dependencias npm locales del puente
├── src/                            # Núcleo Python organizado por capas
│   ├── core/                       # Configuración (.env) y modelos Pydantic
│   ├── extraction/                 # Visión con Gemini + failover de modelos
│   ├── business/                   # Reglas, catálogo PDV y orquestación
│   ├── infrastructure/             # Oracle, MySQL, cliente Web HTTP y SQLite
│   └── transport/                  # bridge_worker.py (stdio) y whatsapp_bot.py
├── catalogos/
│   └── puntos_venta.csv            # Catálogo oficial de puntos de venta
├── tests/
│   └── test_rules_and_parser.py    # Suite de pruebas unitarias
├── ejemplos/                       # Fotos de ejemplo para pruebas
├── referencias/                    # Referencias y archivos históricos
├── data/                           # SQLite (anulados.db), fotos y sesiones WA
└── logs/                           # Logs operativos (bot.log)
```

Para operación diaria, catálogo de mensajes/estados y detalle técnico paso a paso, consulta [docs/MANUAL_BOT_ANULADOS.md](file:///d:/proyectos_new/automatizacion_anulados/docs/MANUAL_BOT_ANULADOS.md).

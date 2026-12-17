# Automatización de Anulados (WhatsApp → Oracle / MySQL)

Bot automatizado que monitorea los grupos de WhatsApp de **SERVIRED (`39628` — Jamundí)** y **MULTIRED (`39627` — Yumbo)**, lee uno o varios formularios desde cada foto usando **Gemini Vision**, consulta la información oficial en **Oracle (`BDMM028`)**, valida las reglas de negocio, registra la anulación e historial en **MySQL (`GAMBLE`)** y responde en el grupo citando la solicitud (enviando alertas privadas en caso de fallo).

---

## Inicio rápido

### 1. Modo principal (`whatsapp-web.js` + Express/Sequelize + Astro/React + worker Python)
```powershell
cd wa_bridge
npm install --ignore-scripts
npm run build
cd ..
node wa_bridge\index.js
```
Al arrancar imprime en consola la URL del **Panel Web en vivo** (por defecto `http://localhost:8080` y la IP del servidor), donde puedes:
- Escanear el **QR de WhatsApp** en SVG desde el navegador.
- Ver **métricas en vivo**, estado de la cola FIFO, logs en tiempo real, configuración y catálogo PDV.
- Buscar, filtrar, editar registros, usar **Astro View Transitions**, generar reportes personalizados y probar/anular fotos.

### 2. Despliegue en servidor Ubuntu con Docker
```bash
cp .env.example .env   # Ajusta tus credenciales, grupos y DASHBOARD_PASSWORD
docker compose up -d --build
docker compose logs -f
```
Luego abre en tu navegador `http://<IP_SERVIDOR_UBUNTU>:8080` para escanear el QR y monitorear el bot.

### 3. Pruebas seguras (`DRY_RUN`) y tests unitarios
```powershell
# Probar una foto individual en simulación
python test_foto.py --zona 39627 --foto <ruta_a_foto.jpg> --texto "se acabo el rollo"

# Ejecutar todas las pruebas unitarias de Python
python -m unittest discover -s tests -v

# Ejecutar pruebas y verificación de Node / TypeScript / Astro
cd wa_bridge
npm run typecheck
npm test
```

---

## Estructura del proyecto

```text
automatizacion_anulados/
├── test_foto.py                    # CLI para pruebas puntuales en simulación
├── requirements.txt                # Dependencias Python (entorno local)
├── requirements-docker.txt         # Dependencias Python livianas para Docker
├── Dockerfile / docker-compose.yml # Despliegue contenerizado para Ubuntu
├── .env / .env.example             # Variables de configuración
├── docs/
│   └── MANUAL_BOT_ANULADOS.md      # Manual completo de usuario y arquitectura
├── wa_bridge/                      # Transporte WhatsApp Web + Servidor Express/Sequelize + Web Astro
│   ├── index.js                    # Cliente whatsapp-web.js + cola FIFO
│   ├── dashboard.js                # Fachada CommonJS hacia server_dist/index.js
│   ├── followup.js / watchdog.js   # Seguimiento de mensajes y watchdog
│   ├── server/                     # Backend POO en TypeScript (Express + Sequelize + controllers/services)
│   ├── web/                        # Frontend Astro 5 + React 19 + Tailwind CSS v4 + Axios + View Transitions
│   └── package.json                # Dependencias npm y scripts de build/test
├── src/                            # Núcleo Python organizado por capas
│   ├── core/                       # Configuración (.env) y modelos Pydantic
│   ├── extraction/                 # Visión con Gemini + failover de modelos
│   ├── business/                   # Reglas, catálogo PDV y orquestación
│   ├── infrastructure/             # Oracle, MySQL, cliente Web HTTP y SQLite
│   ├── reporting/                  # Motor POO de reportes personalizados
│   └── transport/                  # bridge_worker.py (stdio JSON-RPC)
├── catalogos/
│   └── puntos_venta.csv            # Catálogo oficial de puntos de venta
├── tests/                          # Suite de pruebas unitarias Python
├── data/                           # SQLite (anulados.db), fotos y sesiones WA
└── logs/                           # Logs operativos (bot.log)
```

Para operación diaria, catálogo de mensajes/estados y detalle técnico paso a paso, consulta [docs/MANUAL_BOT_ANULADOS.md](file:///d:/proyectos_new/automatizacion_anulados/docs/MANUAL_BOT_ANULADOS.md).

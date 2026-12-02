# Manual de Usuario y Arquitectura Técnica — Bot de Anulados

Documento oficial de operación, mantenimiento y arquitectura técnica del **Bot Automatizado de Anulaciones** para **SERVIRED (Jamundí)** y **MULTIRED (Yumbo)**.

---

## Tabla de Contenido

1. [Resumen general y alcance](#1-resumen-general-y-alcance)
2. [Parte I: Manual de Usuario (Operación diaria)](#2-parte-i-manual-de-usuario-operación-diaria)
   - [2.1 Cómo iniciar y detener el bot](#21-cómo-iniciar-y-detener-el-bot)
   - [2.2 Cómo hacer pruebas sin afectar producción](#22-cómo-hacer-pruebas-sin-afectar-producción)
   - [2.3 Guía para asesores en los grupos de WhatsApp](#23-guía-para-asesores-en-los-grupos-de-whatsapp)
   - [2.4 Interpretación de respuestas, estados y alertas privadas](#24-interpretación-de-respuestas-estados-y-alertas-privadas)
   - [2.5 Configuración en `.env`](#25-configuración-en-env)
   - [2.6 Monitoreo, archivos de auditoría y solución de problemas](#26-monitoreo-archivos-de-auditoría-y-solución-de-problemas)
3. [Parte II: Arquitectura y Cómo Está Construido](#3-parte-ii-arquitectura-y-cómo-está-construido)
   - [3.1 Diagrama general de arquitectura](#31-diagrama-general-de-arquitectura)
   - [3.2 Mapa de archivos y módulos del proyecto](#32-mapa-de-archivos-y-módulos-del-proyecto)
   - [3.3 Flujo técnico paso a paso](#33-flujo-técnico-paso-a-paso)

---

## 1. Resumen general y alcance

El bot monitorea en tiempo real los grupos autorizados de WhatsApp, descarga las fotos de solicitudes de anulación, lee uno o varios formularios mediante **Gemini Vision**, consulta la información oficial del formulario en **Oracle (`BDMM028`)**, valida las reglas de negocio equivalentes al aplicativo **Control de Anulados**, registra la anulación en **MySQL/MariaDB (`GAMBLE`)** junto con su historial, responde citando el mensaje original en el grupo y envía alertas privadas al responsable cuando una solicitud no puede anularse.

| Zona | Empresa | Prefijo de serie típico | Tablas MySQL de registro (`GAMBLE`) |
| :--- | :--- | :--- | :--- |
| `39628` | **SERVIRED (Jamundí)** | `G1S` | `ANULADOS_NEW_JAMUNDI` y `HIST_ANULADOS_NEW_JAMUNDI` |
| `39627` | **MULTIRED (Yumbo)** | `G1M` | `ANULADOS_NEW_YUMBO` y `HIST_ANULADOS_NEW_YUMBO` |

> [!NOTE]
> Las inserciones realizadas por el bot en MySQL quedan firmadas con el usuario configurado en `BOT_DB_USER_LABEL` (por defecto `BOT_ANULADOS`) en las columnas `LOGIN` y `CREADOR_R`.

---

## 2. Parte I: Manual de Usuario (Operación diaria)

### 2.1 Cómo iniciar y detener el bot

#### Opción principal recomendada (`whatsapp-web.js` + worker Python)

Ejecuta desde la raíz del proyecto (`D:\proyectos_new\automatizacion_anulados`):

```powershell
node wa_bridge\index.js
```

- **Primera vinculación:** Se mostrará el QR en la terminal **y también una URL del Panel Web** (ej. `http://localhost:8080` o `http://<IP_SERVIDOR>:8080`) para escanear el QR directamente desde el navegador en **WhatsApp → Dispositivos vinculados → Vincular un dispositivo**.
- **Panel Web integrado:** Desde esa misma URL puedes monitorear el estado de conexión, pausar/reanudar la cola FIFO, lanzar barrido manual, generar un nuevo QR, consultar registros con foto original, exportar CSV y ver logs en tiempo real.
- **Sesiones posteriores:** La sesión queda guardada en `data/wwebjs_auth`, por lo que al reiniciar no pedirá QR salvo que cierres la sesión desde el teléfono.
- **Modo visible (depuración):** Por defecto Chrome corre oculto (`headless=true`). Si deseas ver la ventana de Chrome, ejecútalo así:

```powershell
$env:WWEBJS_HEADLESS='false'; node wa_bridge\index.js
```

- **Barrido al arrancar:** Al conectarse (`ready`), el bot revisa las últimas `WA_PROCESS_LAST_ON_START` imágenes recientes de cada grupo monitoreado y encola únicamente las que no hayan sido procesadas previamente en SQLite.

#### Opción de respaldo (Playwright Python)

Si alguna vez requieres usar el transporte anterior basado en navegador automatizado directo:

```powershell
python run_bot.py
```

Utiliza el perfil persistente ubicado en `data/whatsapp_profile`.

#### Detener el bot de forma segura

Presiona **`Ctrl + C`** en la terminal. Tanto `wa_bridge\index.js` como `run_bot.py` cierran limpiamente el cliente de WhatsApp y finalizan el proceso trabajador de Python.

---

### 2.2 Cómo hacer pruebas sin afectar producción

1. **Simulación completa en WhatsApp (`DRY_RUN=true`)**
   - En `.env`, configura `DRY_RUN=true`.
   - El bot leerá la foto con Gemini, consultará Oracle y validará todas las reglas de negocio, pero **no insertará nada en MySQL**.
   - Si además quieres ver las respuestas simuladas en el grupo durante pruebas, define `WA_REPLY_IN_DRY_RUN=true` (en producción/silencio de pruebas usa `false`).

2. **Prueba puntual de una foto o caso manual desde consola (`test_foto.py`)**

```powershell
# Prueba con imagen en modo simulación (DRY_RUN forzado por defecto)
python test_foto.py --zona 39628 --foto "data\fotos\ejemplo.jpg" --texto "No imprimió valor 6000"

# Prueba directa de reglas/BD sin pasar por Gemini
python test_foto.py --zona 39627 --serie G1M --numero 0005469071 --motivo "NO IMPRESO" --nota "No imprimio la serie" --valor 6000
```

> [!WARNING]
> `test_foto.py` ejecuta siempre en simulación (`DRY_RUN=true`) **a menos que agregues explícitamente `--live`**, opción que sí registra la anulación real en base de datos.

3. **Pruebas automáticas unitarias**

```powershell
python -m unittest discover -s tests -v
```

Verifica el parser, reglas de negocio, catálogo de puntos de venta, backend directo, SQLite, failover de Gemini y comandos del puente sin conectarse a WhatsApp ni modificar bases de datos reales.

---

### 2.3 Guía para asesores en los grupos de WhatsApp

Para que el bot procese la anulación en el primer intento:

1. **Enviar la foto en el grupo correcto:**
   - Solicitudes de **SERVIRED (`G1S`)** en el grupo configurado en `WA_GROUP_SERVIRED`.
   - Solicitudes de **MULTIRED (`G1M`)** en el grupo configurado en `WA_GROUP_MULTIRED`.
2. **Datos legibles (en la foto o en el texto que acompaña la imagen):**
   - **Serie y número de formulario** (ej. `G1S 0005084540`, `G1M 0005469071`, `100...` o `200...`).
   - **Valor exacto del formulario** en pesos colombianos (debe coincidir con el valor registrado en sistema).
   - **Motivo / causal clara** (ej. *"No imprimió"*, *"Se acabó el rollo"*, *"Bien impreso — error en valor"*, *"Error en lotería"*).
   - **Punto de venta** (si viene indicado en el texto o papel; el sistema prioriza el código oficial de Oracle cuando existe).
3. **Varios formularios en una sola foto:** Soportado; el bot extrae y procesa cada formulario de forma independiente y consolida la respuesta numerada (`(1/N)`, `(2/N)`).
4. **Qué ignora el bot automáticamente:**
   - Mensajes de solo texto sin foto.
   - Devoluciones de loterías físicas o fracciones (`"devolucion de loter..."`, `"fraccion"`).
   - Imágenes que Gemini clasifica como no relacionadas con anulaciones (stickers, memes, recibos de otros trámites).
   - Mensajes ya procesados previamente (por ID de WhatsApp en SQLite).

---

### 2.4 Interpretación de respuestas, estados y alertas privadas

| Estado interno | ¿Responde en el grupo? | ¿Envía alerta privada? | Significado y mensaje típico |
| :--- | :--- | :--- | :--- |
| **`ANULADO`** | Sí (citando la foto) | No | ✅ `*ANULADO*` con ID/Código generado, Empresa, Formulario, Valor, Motivo, Causal y Observación. |
| **`DRY_RUN`** | Solo si `WA_REPLY_IN_DRY_RUN=true` | No | 🧪 `*SIMULACIÓN (DRY_RUN) — LISTO PARA ANULAR*` (no inserta en BD). |
| **`REVISION_MANUAL`** (precio no coincide) | Sí (citando la foto) | Sí | ⚠️ `*PRECIO NO COINCIDE*` indicando el valor leído en la foto para que lo verifiquen y vuelvan a enviarlo. **No revela el precio del sistema.** |
| **`REVISION_MANUAL`** (otros casos) | Sí (citando la foto) | Sí | ⚠️ `*REQUIERE REVISIÓN MANUAL*` (baja confianza/foto borrosa, serie no coincide, falta precio). |
| **`RECHAZADO`** | Sí (citando la foto) | Sí | ❌ `*NO SE PUDO ANULAR*` (fuera de hora de cierre, serie de otra zona, `BIEN IMPRESO < $6.000` sin exención, formulario inexistente o vencido). |
| **`DUPLICADO`** | **No (silencioso)** | **No** | El formulario ya estaba anulado en el sistema o en SQLite. Se registra únicamente en `logs/bot.log` y SQLite. |
| **`IGNORADO`** | **No (silencioso)** | **No** | No corresponde a una anulación (ej. devolución de lotería o imagen ajena). |
| **`ERROR`** | Sí | Sí | Error técnico inesperado durante la consulta o registro; queda trazado en `logs/bot.log`. |

> [!TIP]
> **¿Por qué a veces un mensaje enviado en el grupo se ve con un solo chulo (✓)?**
> En grupos de WhatsApp, un solo chulo indica que el mensaje ya salió y está en los servidores de WhatsApp, pero al menos un participante del grupo tiene el teléfono apagado o sin conexión. Quienes están en línea ya lo reciben y pueden verlo.

Las **alertas privadas** se envían automáticamente al número definido en `WA_ALERT_PHONE` (normalizado al formato internacional de Colombia `57...`) con encabezado `🚨 *ALERTA — NO SE PUDO ANULAR*`, grupo, solicitante, texto original y detalle de cada formulario fallido.

---

### 2.5 Configuración en `.env`

Usa [.env.example](file:///d:/proyectos_new/automatizacion_anulados/.env.example) como plantilla. **Nunca compartas ni subas tu `.env` real con contraseñas o API keys.**

| Variable | Ejemplo / Valor por defecto | Función |
| :--- | :--- | :--- |
| `BACKEND_MODE` | `db` | `db` (Oracle + MySQL directo, recomendado) o `web` (HTTP al aplicativo PHP). |
| `BOT_DB_USER_LABEL` | `BOT_ANULADOS` | Usuario estampado en `LOGIN` / `CREADOR_R` en MySQL. |
| `CA_BASE_URL`, `CA_USER`, `CA_PASS` | `http://.../controlanulados2/` | Credenciales de respaldo cuando `BACKEND_MODE=web`. |
| `ORACLE_HOST`, `ORACLE_PORT`, `ORACLE_SID` | `10.167.27.90`, `1521`, `BDMM028` | Servidor Oracle de solo lectura para consultar formularios. |
| `ORACLE_USER`, `ORACLE_PASS` | `TU_USUARIO_ORACLE` | Usuario/clave de consulta en Oracle. |
| `ORACLE_CLIENT_DIR` | `C:\app\Aplicaciones\product\21c\dbhomeXE\bin` | Ruta del Oracle Instant Client para habilitar modo *thick* (requerido por Oracle 11g). |
| `MYSQL_HOST`, `MYSQL_PORT`, `MYSQL_DB` | `172.20.1.92`, `3306`, `GAMBLE` | Servidor MariaDB/MySQL donde se insertan las anulaciones. |
| `MYSQL_USER`, `MYSQL_PASS` | `TU_USUARIO_MYSQL` | Usuario/clave con permisos de lectura/inserción en `ANULADOS_NEW_*` y `HIST_ANULADOS_NEW_*`. |
| `DRY_RUN` | `true` / `false` | `true` simula sin escribir en MySQL; `false` ejecuta anulaciones reales. |
| `GEMINI_API_KEY` | `(API key)` | Clave de Google AI Studio para lectura de imágenes. |
| `GEMINI_MODEL` | `gemini-4-hydrogen` | Modelo principal de visión (con failover automático si falla). |
| `WA_GROUP_SERVIRED` | `ANULADOS JAMUNDÍ` | Nombre del grupo WhatsApp asignado a zona `39628` (SERVIRED). |
| `WA_GROUP_MULTIRED` | `Anulados` | Nombre del grupo WhatsApp asignado a zona `39627` (MULTIRED). |
| `WA_PROCESS_OWN_PHOTOS` | `true` | `true` permite procesar también fotos enviadas desde la cuenta vinculada al bot. |
| `WA_REPLY_IN_DRY_RUN` | `false` | Controla si responde en WhatsApp cuando `DRY_RUN=true`. |
| `WA_ALERT_PHONE` | `573242675789` | Número privado que recibe alertas de fallos (`RECHAZADO`, `REVISION_MANUAL`, `ERROR`). |
| `WA_PROCESS_LAST_ON_START` | `2` | Cantidad de fotos recientes por grupo a revisar automáticamente al iniciar. |
| `WA_FOLLOWUP_TEXT_SECONDS` | `6` | Segundos de espera tras una foto para adjuntar texto aclaratorio enviado aparte (`0` = deshabilitado). |
| `WA_POLL_SECONDS`, `WA_HEADLESS` | `6`, `false` | Usados por el modo respaldo Playwright (`run_bot.py`). |
| `MIN_CONFIDENCE` | `0.75` | Confianza mínima (0.0 a 1.0) exigida a Gemini para anular automáticamente. |
| `REQUIRE_PRICE_MATCH` | `true` | Exige que el precio leído en la foto/texto coincida con Oracle. |
| `PRICE_TOLERANCE_COP` | `0` | Tolerancia en pesos para la comparación de precio (`0` = coincidencia exacta). |
| `REQUIRE_ANULADO_MARK` | `true` | Exige que en la foto aparezca escrita o marcada la palabra `ANULADO` / `ANULAR` sobre el formulario; si falta, rechaza y solicita escribirla. |
| `DASHBOARD_HOST` | `0.0.0.0` | Interfaz de red donde escucha el panel web (`0.0.0.0` permite acceso desde la red/Docker). |
| `DASHBOARD_PORT` | `8080` | Puerto HTTP del panel web (QR, métricas, registros y logs). |
| `DASHBOARD_PASSWORD` | `(vacío)` | Si defines una clave, protege el acceso al panel web con pantalla de inicio de sesión. |

---

### 2.5.1 Despliegue en servidor Ubuntu con Docker

El proyecto incluye [Dockerfile](file:///d:/proyectos_new/automatizacion_anulados/Dockerfile), [docker-compose.yml](file:///d:/proyectos_new/automatizacion_anulados/docker-compose.yml) y [requirements-docker.txt](file:///d:/proyectos_new/automatizacion_anulados/requirements-docker.txt) con **Node.js 22**, **Python 3**, **Chromium headless** y **Oracle Instant Client Basic Lite Linux x64** preconfigurado.

1. Copia el proyecto al servidor Ubuntu y configura `.env` (asegúrate de definir `DASHBOARD_PASSWORD` si estará accesible en la red).
2. Inicia el contenedor en segundo plano:
   ```bash
   docker compose up -d --build
   ```
3. Revisa la URL impresa al arrancar:
   ```bash
   docker compose logs -f
   ```
4. Abre `http://<IP_DEL_SERVIDOR>:8080` en tu navegador para escanear el QR de WhatsApp y ver el comportamiento en tiempo real.
5. Las carpetas `./data`, `./logs` y `./catalogos` quedan montadas como volúmenes persistentes para no perder la sesión de WhatsApp, la base SQLite (`data/anulados.db`) ni las fotos descargadas al actualizar el contenedor.

---

### 2.5.2 Despliegue con Jenkins, Nginx y Cloudflare

1. **Carpeta fija de persistencia en Ubuntu** (fuera del workspace temporal de Jenkins, con permisos propios del usuario `jenkins`):
   - El pipeline crea automáticamente `/var/lib/jenkins/bot-anulados/{data/fotos,data/wwebjs_auth,logs,catalogos}`.
   - Para las variables de entorno (`.env`), sube tu archivo `.env` en **Jenkins → Administrar Jenkins → Credentials → Add Credentials** como **Kind: `Secret file`** con **ID: `bot-anulados-env`** (o créalo manualmente en `/var/lib/jenkins/bot-anulados/.env` con `chmod 600`).
2. **Nginx como proxy reverso** usando **Nginx Proxy Manager** o [deploy/nginx-bot-anulados.conf](file:///d:/proyectos_new/automatizacion_anulados/deploy/nginx-bot-anulados.conf):
   - En Nginx Proxy Manager apunta al host `10.98.98.116` (o el nombre del servicio en red Docker) y puerto `8080`, activando **Websockets Support** y desactivando **Cache Assets**.
   - El bloque `location = /api/events` con `proxy_buffering off;` y `X-Accel-Buffering: no` evita que el QR y los logs en vivo (SSE) se congelen.
3. **Cloudflare:**
   - **Opción A (Proxy SSL naranja):** apunta tu registro DNS a la IP pública del servidor con modo **SSL/TLS → Full (Strict)** (opcional: protege la URL con **Cloudflare Access / Zero Trust**).
   - **Opción B (Solo DNS / IP privada o Cloudflare Tunnel):** para IPs privadas (`Solo DNS`) usa certificado Let's Encrypt con **DNS Challenge → Cloudflare**, o usa [deploy/cloudflared-config.example.yml](file:///d:/proyectos_new/automatizacion_anulados/deploy/cloudflared-config.example.yml) apuntando a `http://127.0.0.1:8080`.
4. **Jenkins:**
   - Crea un Pipeline en Jenkins apuntando al repositorio y al archivo [Jenkinsfile](file:///d:/proyectos_new/automatizacion_anulados/Jenkinsfile) (asegúrate de que el usuario `jenkins` pertenezca al grupo `docker`).
   - En cada ejecución, Jenkins crea la carpeta persistente en `/var/lib/jenkins/bot-anulados`, copia la credencial `bot-anulados-env`, construye la imagen, corre `node --check` y `unittest` dentro del contenedor, despliega con `COMPOSE_PROJECT_NAME=bot-anulados` y `DASHBOARD_BIND=0.0.0.0`, y verifica `http://127.0.0.1:8080/api/health`.

---

### 2.6 Monitoreo, archivos de auditoría y solución de problemas

| Recurso | Ruta | Uso |
| :--- | :--- | :--- |
| **Log unificado** | `logs/bot.log` | Traza completa de extracción Gemini, consultas Oracle/MySQL, resultados (`ANULADO`, `DUPLICADO`, errores) y worker. |
| **Base SQLite local** | `data/anulados.db` | Bitácora local en tabla `solicitudes` y control anti-duplicados por `wa_message_id` y `(zona, serie, numero, estado)`. |
| **Fotos descargadas** | `data/fotos/` | Copia local de cada imagen recibida para trazabilidad y reprocesamiento. |
| **Sesión WhatsApp (`whatsapp-web.js`)** | `data/wwebjs_auth/` | Credenciales locales de `LocalAuth` para no re-escanear QR en cada reinicio. |
| **Catálogo Puntos de Venta** | `catalogos/puntos_venta.csv` | Catálogo CSV por zona (`39627`/`39628`) usado como respaldo cuando Oracle no trae punto de venta o para normalizar nombres. |

#### Solución rápida de problemas frecuentes

- **Se desconecta o pide QR de nuevo:** Detén el bot, verifica que no haya otra sesión Web abierta de más, borra `data/wwebjs_auth` si la sesión quedó corrupta y vuelve a ejecutar `node wa_bridge\index.js` para escanear el QR.
- **No encuentra un grupo al iniciar:** Revisa que el nombre exacto del grupo en WhatsApp coincida con `WA_GROUP_SERVIRED` o `WA_GROUP_MULTIRED` en `.env` (el puente normaliza espacios extras y mayúsculas/minúsculas, pero el texto debe coincidir).
- **Error conectando a Oracle (`DPY-3010` o modo thin):** Verifica que `ORACLE_CLIENT_DIR` apunte a la carpeta `bin` del cliente Oracle (ej. `C:\app\Aplicaciones\product\21c\dbhomeXE\bin`) y que exista conectividad de red a `10.167.27.90:1521`.
- **Errores temporales `429` o `503` en Gemini:** El bot reintenta automáticamente con backoff y pasa al siguiente modelo de respaldo configurado en `FALLBACK_GEMINI_MODELS`; si todos fallan por cuota diaria, revisa la clave/cuota en Google AI Studio.
- **No encontró Google Chrome (`No se encontró Google Chrome local`):** Instala Chrome en la ruta estándar o define la variable de entorno `CHROME_PATH` apuntando a `chrome.exe`.

---

## 3. Parte II: Arquitectura y Cómo Está Construido

### 3.1 Diagrama general de arquitectura

```mermaid
flowchart LR
    WA["WhatsApp Web (Grupos SERVIRED y MULTIRED)"] -->|"Eventos QR / ready / message_create"| NODE["wa_bridge/index.js (Node.js + whatsapp-web.js + Cola FIFO)"]
    NODE -->|"JSON-lines por stdin"| PY["src/transport/bridge_worker.py (Worker Python persistente)"]
    PY -->|"JSON-lines por stdout"| NODE
    PY --> PROC["AnnulmentProcessor (src/business/processor.py)"]
    PROC -->|"1. Leer foto y texto"| VIS["Gemini Vision (src/extraction/vision.py)"]
    PROC -->|"2. Consultar formulario y UBCNEG"| ORA["Oracle BDMM028 (src/infrastructure/db_backend.py)"]
    PROC -->|"3. Normalizar PDV"| PDV["Catalogo PDV CSV (src/business/puntos_venta.py)"]
    PROC -->|"4. Validar reglas"| RUL["Motor de Reglas (src/business/rules.py)"]
    PROC -->|"5. Insertar anulacion + historial"| MYS["MySQL/MariaDB GAMBLE (src/infrastructure/db_backend.py)"]
    PROC -->|"6. Auditoria y dedup"| SQL["SQLite (src/infrastructure/storage.py)"]
    NODE -->|"Cita respuesta al grupo y envia alerta privada"| WA
```

La arquitectura separa el **transporte de mensajería** (Node.js con `whatsapp-web.js`, más estable frente a cambios de DOM de WhatsApp Web) del **núcleo de negocio** (Python organizado por capas), comunicados por un canal persistente `stdin`/`stdout` en formato **JSON-lines** (`UTF-8`), evitando abrir una nueva instancia de Python o reconectar a Oracle/MySQL en cada foto.

---

### 3.2 Estructura de carpetas y mapa de módulos

```text
automatizacion_anulados/
├── run_bot.py                        # Entrada alternativa (Playwright)
├── test_foto.py                      # CLI de pruebas sobre foto o datos manuales
├── requirements.txt                  # Dependencias Python
├── .env / .env.example               # Configuración de entorno
├── README.md                         # Portada e inicio rápido
├── docs/
│   └── MANUAL_BOT_ANULADOS.md        # Manual de usuario y arquitectura
├── wa_bridge/                        # Transporte WhatsApp Web en Node.js
│   ├── index.js                      # Cliente whatsapp-web.js + cola FIFO
│   ├── package.json                  # Dependencias Node (sin Chromium extra)
│   └── node_modules/
├── src/                              # Motor de negocio Python por capas
│   ├── core/                         # Configuración y modelos Pydantic
│   │   ├── config.py
│   │   └── models.py
│   ├── extraction/                   # Lectura visual con Gemini + failover
│   │   └── vision.py
│   ├── business/                     # Reglas de negocio, catálogo PDV y orquestación
│   │   ├── processor.py
│   │   ├── puntos_venta.py
│   │   └── rules.py
│   ├── infrastructure/               # Bases de datos, cliente web y SQLite
│   │   ├── db_backend.py
│   │   ├── control_anulados.py
│   │   └── storage.py
│   └── transport/                    # Puentes de entrada WhatsApp
│       ├── bridge_worker.py          # Worker stdio para wa_bridge
│       └── whatsapp_bot.py           # Cliente Playwright de respaldo
├── catalogos/
│   └── puntos_venta.csv              # Catálogo oficial de puntos de venta
├── tests/
│   └── test_rules_and_parser.py      # Suite unitaria (unittest)
├── ejemplos/                         # Imágenes de prueba
├── referencias/                      # Referencias y respaldos históricos
│   └── controlanulados3.zip
├── data/                             # Datos en ejecución (SQLite, fotos, sesiones)
└── logs/                             # Logs de operación (bot.log)
```

| Archivo | Capa / Lenguaje | Responsabilidad principal |
| :--- | :--- | :--- |
| [wa_bridge/index.js](file:///d:/proyectos_new/automatizacion_anulados/wa_bridge/index.js) | Transporte (`Node.js`) | Maneja Chrome local, `LocalAuth`, QR en terminal, catch-up inicial, deduplicación en memoria, descarga de medios (`msg.downloadMedia()`), cola FIFO secuencial, respuestas citadas (`msg.reply`) y alertas privadas. |
| [wa_bridge/package.json](file:///d:/proyectos_new/automatizacion_anulados/wa_bridge/package.json) | Transporte (`npm`) | Declara dependencias `whatsapp-web.js` y `qrcode-terminal` sin descargar Chromium embebido. |
| [src/transport/bridge_worker.py](file:///d:/proyectos_new/automatizacion_anulados/src/transport/bridge_worker.py) | Transporte (`Python`) | Inicializa Oracle/MySQL al arrancar, emite el handshake `ready` saneado (sin credenciales) y atiende comandos `is_processed` y `process_photo` manteniendo los logs fuera de `stdout`. |
| [src/transport/whatsapp_bot.py](file:///d:/proyectos_new/automatizacion_anulados/src/transport/whatsapp_bot.py) | Transporte (`Playwright`) | Implementación de respaldo mediante automatización directa de navegador Playwright. |
| [run_bot.py](file:///d:/proyectos_new/automatizacion_anulados/run_bot.py) | Entrada (`Python`) | Punto de entrada alternativo para iniciar el bot con Playwright (`src/transport/whatsapp_bot.py`). |
| [test_foto.py](file:///d:/proyectos_new/automatizacion_anulados/test_foto.py) | Pruebas CLI (`Python`) | Ejecuta el pipeline sobre una imagen o parámetros manuales sin abrir WhatsApp (`DRY_RUN` por defecto, `--live` para producción). |
| [src/core/config.py](file:///d:/proyectos_new/automatizacion_anulados/src/core/config.py) | Core (`Settings`) | Carga `.env`, normaliza teléfonos de alerta (`57...`), rutas (`data/`, `logs/`, `fotos/`) y parámetros de negocio. |
| [src/core/models.py](file:///d:/proyectos_new/automatizacion_anulados/src/core/models.py) | Core (`Pydantic`) | Define constantes (`ZONA_NAMES`, `ZONA_POR_SERIE`, `EXEMPT_LOTTERY_CODES`, `VALID_MOTIVOS`, `VALID_NOTAS`) y esquemas `ExtractedTicket`, `ExtractedBatch`, `LookupResult`, `ValidationResult`, `ProcessOutcome`. |
| [src/extraction/vision.py](file:///d:/proyectos_new/automatizacion_anulados/src/extraction/vision.py) | Extracción (`Gemini REST`) | Preprocesa la imagen con Pillow (`exif_transpose`, JPEG), fuerza salida JSON estructurada (`_EXTRACTION_SCHEMA`) y realiza failover automático entre modelos Gemini ante errores transitorios. |
| [src/business/puntos_venta.py](file:///d:/proyectos_new/automatizacion_anulados/src/business/puntos_venta.py) | Negocio (`Catálogo CSV`) | Carga [catalogos/puntos_venta.csv](file:///d:/proyectos_new/automatizacion_anulados/catalogos/puntos_venta.csv) y resuelve coincidencias por nombre/número para normalizar el campo `Observaciones`. |
| [src/business/rules.py](file:///d:/proyectos_new/automatizacion_anulados/src/business/rules.py) | Negocio (`Reglas`) | Implementa todas las validaciones estrictas previas a anular (confianza, serie vs zona, cierre de lotería, precio, mínimos). |
| [src/business/processor.py](file:///d:/proyectos_new/automatizacion_anulados/src/business/processor.py) | Negocio (`Orquestador`) | Coordina extracción → inferencias por texto → lookup → validación → registro → persistencia SQLite → formateo de respuestas y alertas (`AnnulmentProcessor`). |
| [src/infrastructure/db_backend.py](file:///d:/proyectos_new/automatizacion_anulados/src/infrastructure/db_backend.py) | Infraestructura (`oracledb` + `pymysql`) | Ejecuta `DirectAnuladosDBClient`: inicializa Oracle Client en modo *thick*, consulta el formulario en `BDMM028`, verifica duplicados e inserta en MySQL `GAMBLE` + historial. |
| [src/infrastructure/control_anulados.py](file:///d:/proyectos_new/automatizacion_anulados/src/infrastructure/control_anulados.py) | Infraestructura (`requests`) | Cliente HTTP alternativo (`ControlAnuladosClient`) contra el aplicativo web PHP cuando `BACKEND_MODE=web`. |
| [src/infrastructure/storage.py](file:///d:/proyectos_new/automatizacion_anulados/src/infrastructure/storage.py) | Infraestructura (`sqlite3`) | Administra `data/anulados.db` (tabla `solicitudes` e índice `idx_ticket_estado`). |
| [tests/test_rules_and_parser.py](file:///d:/proyectos_new/automatizacion_anulados/tests/test_rules_and_parser.py) | Pruebas (`unittest`) | Suite automatizada de pruebas unitarias (27 pruebas cubriendo parser, reglas, backend DB, lotes, failover Gemini, alertas silenciosas y puente). |

---

### 3.3 Flujo técnico paso a paso

1. **Detección, catch-up y cola FIFO ([wa_bridge/index.js](file:///d:/proyectos_new/automatizacion_anulados/wa_bridge/index.js))**
   - Al arrancar, Node lanza `python -u -m src.transport.bridge_worker` (`PYTHONUTF8=1`) y espera el evento `ready` con la configuración saneada.
   - Una vez conectado a WhatsApp Web con `LocalAuth`, escucha `message_create` y en el evento `ready` consulta los últimos mensajes (`fetchMessages({ limit: 15 })`) filtrando hasta `WA_PROCESS_LAST_ON_START` fotos por grupo monitoreado.
   - Cada imagen pasa por deduplicación en memoria (`seenIds`) y verificación `is_processed` en SQLite; las fotos en vivo esperan `WA_FOLLOWUP_TEXT_SECONDS` para adjuntar cualquier mensaje aclaratorio enviado aparte por el mismo remitente antes de entrar a la **cola FIFO secuencial** (`fifoQueue`).
   - Desde el **Panel Web** también puedes consultar la **bandeja de pendientes** (`REVISION_MANUAL` / `ERROR` sin resolver), **reprocesar** con Gemini, **corregir y anular manualmente** (con respuesta opcional en WhatsApp) o marcar un caso como resuelto.
   - Descarga la imagen en base64 mediante `msg.downloadMedia()` (con reintentos) y la guarda en `data/fotos/`.

2. **Extracción visual multi-formulario ([src/extraction/vision.py](file:///d:/proyectos_new/automatizacion_anulados/src/extraction/vision.py))**
   - Envía la imagen y el texto de WhatsApp a la API de Gemini usando `responseSchema` (`_EXTRACTION_SCHEMA`), clasificando primero si el trámite realmente corresponde a una anulación (`es_anulacion`) y extrayendo un arreglo `formularios` (permite 1 o más colillas en la misma foto).
   - Ante códigos `429`, `500`, `502`, `503` o `504`, reintenta errores transitorios y cambia al siguiente modelo gratuito de `FALLBACK_GEMINI_MODELS`: `gemini-4-hydrogen` → `gemini-3.5-flash-lite` → `gemini-3.8-flash` → `gemini-3.6-flash` → `gemini-3.1-flash-lite`; si el error `429` es por cuota diaria o límite `0`, salta de inmediato al siguiente modelo con enfriamiento temporal.

3. **Consulta oficial en Oracle `BDMM028` ([src/infrastructure/db_backend.py](file:///d:/proyectos_new/automatizacion_anulados/src/infrastructure/db_backend.py))**
   - Activa `oracledb` en modo *thick* usando `ORACLE_CLIENT_DIR` (necesario para Oracle 11g).
   - Consulta las tablas `formularios`, `detalleformularios`, `loteries`, `personas` y la función `GAMBLE.FUNPORCENTAJEUTILIDAD` filtrando por `ZONA`, `SERIE`, `NUMERO`, `TOTALPAGADO > 0` y fecha de sorteo vigente (`>= TRUNC(SYSTIMESTAMP AT TIME ZONE 'America/Bogota')`).
   - Trae datos clave para validación y registro: `CONSECUTIVO`, `TOTALPAGADO`, `UTILIDAD`, `DOCUMENTO_VENDEDOR`, `VENDEDOR`, `HORAFINALVENTA`, `DIA_CIERRE`, `ES_EXENTO_MINIMO` y `UBCNEG_TRTRIO_CODIGO` (código oficial de punto de venta).

4. **Normalización del Punto de Venta ([src/business/puntos_venta.py](file:///d:/proyectos_new/automatizacion_anulados/src/business/puntos_venta.py) y [src/business/processor.py](file:///d:/proyectos_new/automatizacion_anulados/src/business/processor.py))**
   - Si Oracle retorna `UBCNEG_TRTRIO_CODIGO`, se prioriza ese código oficial sobre cualquier punto escrito a mano en la foto.
   - Si no viene código o no coincide, se busca coincidencia aproximada en [catalogos/puntos_venta.csv](file:///d:/proyectos_new/automatizacion_anulados/catalogos/puntos_venta.csv) por zona para estandarizar `OBSERVACIONES_REGISTRO`.

5. **Validación estricta de reglas ([src/business/rules.py](file:///d:/proyectos_new/automatizacion_anulados/src/business/rules.py))**
   - `confianza >= MIN_CONFIDENCE` (por defecto `0.75`).
   - Serie válida (`G1S`, `G1M`, `100`, `200`) y coherente con la zona del grupo (`G1S` ↔ `39628` SERVIRED, `G1M` ↔ `39627` MULTIRED).
   - Motivo (`EN BLANCO`, `BIEN IMPRESO`, `MAL IMPRESO`, `NO IMPRESO`, `PROMOCIONAL`) y causal (`VALID_NOTAS`) válidos.
   - Que no aparezca ya anulado en MySQL (`DUPLICADO` → silencioso en WhatsApp).
   - Horario de cierre evaluado en zona horaria `America/Bogota` con `fecha_sorteo`, `hora_final` y `dia_cierre`.
   - Coincidencia exacta de precio foto/texto vs `TOTALPAGADO` en Oracle (si falla, responde `⚠️ PRECIO NO COINCIDE` sin mostrar el precio del sistema).
   - La cédula visible en la foto no se compara con la registrada en el sistema.
   - Regla de valor mínimo: `BIEN IMPRESO` exige valor `>= $6.000` salvo productos exentos (`306`, `308`, `DOMINGUERO`, `QUINCENAZO`); `PROMOCIONAL` solo aplica a exentos.

6. **Registro transaccional en MySQL `GAMBLE` y auditoría ([src/infrastructure/db_backend.py](file:///d:/proyectos_new/automatizacion_anulados/src/infrastructure/db_backend.py), [src/infrastructure/storage.py](file:///d:/proyectos_new/automatizacion_anulados/src/infrastructure/storage.py))**
   - Verifica nuevamente por `SERIE` en `ANULADOS_NEW_JAMUNDI` o `ANULADOS_NEW_YUMBO` antes de insertar para evitar duplicados por concurrencia.
   - Aplica estado según motivo: si `motivo == "NO IMPRESO"`, inserta `ESTADO='PENDIENTE'` y `ESTADO_ENTREGA='N'`; en los demás casos `ESTADO=''` y `ESTADO_ENTREGA='P'`.
   - Inserta el registro principal en `ANULADOS_NEW_*` obteniendo el `CODIGO` autoincremental (`lastrowid`) e inserta inmediatamente la traza en `HIST_ANULADOS_NEW_*`.
   - Guarda la solicitud y su resultado en SQLite (`data/anulados.db`, tabla `solicitudes`), y devuelve a Node.js `reply_text` y `alert_text` para despacharlos por WhatsApp.

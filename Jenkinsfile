pipeline {
    agent any

    options {
        timestamps()
        disableConcurrentBuilds()
    }

    environment {
        COMPOSE_PROJECT_NAME = 'bot-anulados'
        APP_DATA_ROOT        = '/var/lib/jenkins/bot-anulados'
        BOT_ENV_FILE         = '/var/lib/jenkins/bot-anulados/.env'
        BOT_DATA_DIR         = '/var/lib/jenkins/bot-anulados/data'
        BOT_LOGS_DIR         = '/var/lib/jenkins/bot-anulados/logs'
        BOT_CATALOGOS_DIR    = '/var/lib/jenkins/bot-anulados/catalogos'
        DASHBOARD_BIND       = '0.0.0.0'
        DASHBOARD_HOST_PORT  = '8085'
    }

    stages {
        stage('Preparar persistencia en Ubuntu') {
            steps {
                sh '''
                    set -e
                    mkdir -p "${BOT_DATA_DIR}/fotos" "${BOT_DATA_DIR}/wwebjs_auth" "${BOT_LOGS_DIR}" "${BOT_CATALOGOS_DIR}"
                    if [ ! -f "${BOT_CATALOGOS_DIR}/puntos_venta.csv" ] && [ -f "catalogos/puntos_venta.csv" ]; then
                        cp "catalogos/puntos_venta.csv" "${BOT_CATALOGOS_DIR}/puntos_venta.csv"
                    fi
                '''
                script {
                    try {
                        withCredentials([file(credentialsId: 'bot-anulados-env', variable: 'ENV_SECRET_FILE')]) {
                            sh '''
                                set -e
                                cp "$ENV_SECRET_FILE" "$BOT_ENV_FILE"
                                chmod 600 "$BOT_ENV_FILE"
                            '''
                        }
                    } catch (err) {
                        echo "Credencial Secret file 'bot-anulados-env' no configurada en Jenkins; se usará ${BOT_ENV_FILE} si ya existe en el servidor."
                    }
                }
                sh '''
                    set -e
                    if [ ! -f "${BOT_ENV_FILE}" ]; then
                        echo "ERROR: Falta ${BOT_ENV_FILE}. Sube tu .env en Jenkins como Secret file con ID 'bot-anulados-env' o créalo manualmente en ${BOT_ENV_FILE}."
                        exit 1
                    fi
                '''
            }
        }

        stage('Construir imagen Docker') {
            steps {
                sh 'docker compose build'
            }
        }

        stage('Validar sintaxis y pruebas unitarias') {
            steps {
                sh '''
                    set -e
                    docker compose run --rm --no-deps bot-anulados sh -c 'test -f wa_bridge/web_dist/index.html && test -f wa_bridge/server_dist/index.js && node --check wa_bridge/index.js && node --check wa_bridge/dashboard.js && node --check wa_bridge/watchdog.js && node --test wa_bridge/followup.test.js wa_bridge/watchdog.test.js wa_bridge/dashboard.test.js && /opt/venv/bin/python -m unittest discover -s tests -v'
                '''
            }
        }

        stage('Desplegar servicio') {
            steps {
                sh 'docker compose up -d --force-recreate --remove-orphans'
            }
        }

        stage('Verificar salud del panel') {
            steps {
                sh '''
                    set -e
                    URL="http://127.0.0.1:${DASHBOARD_HOST_PORT}/api/health"
                    for i in $(seq 1 15); do
                        if curl -fsS "$URL"; then
                            echo ""
                            docker compose ps
                            exit 0
                        fi
                        echo "Esperando arranque del panel ($i/15)..."
                        sleep 3
                    done
                    echo "ERROR: El panel no respondió en $URL"
                    docker compose logs --tail=80
                    exit 1
                '''
            }
        }
    }

    post {
        failure {
            sh 'ip route get 172.20.1.92 || true; docker compose logs --tail=80 || true'
        }
    }
}

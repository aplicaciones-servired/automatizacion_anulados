pipeline {
    agent any

    options {
        timestamps()
        disableConcurrentBuilds()
    }

    environment {
        APP_DATA_ROOT     = '/opt/bot-anulados'
        BOT_ENV_FILE      = '/opt/bot-anulados/.env'
        BOT_DATA_DIR      = '/opt/bot-anulados/data'
        BOT_LOGS_DIR      = '/opt/bot-anulados/logs'
        BOT_CATALOGOS_DIR = '/opt/bot-anulados/catalogos'
        DASHBOARD_BIND    = '127.0.0.1'
        DASHBOARD_PORT    = '8080'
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
                    if [ ! -f "${BOT_ENV_FILE}" ]; then
                        echo "ERROR: Falta ${BOT_ENV_FILE}. Copia .env.example a ${BOT_ENV_FILE} y configura tus credenciales."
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
                    docker compose run --rm --no-deps bot-anulados sh -c "\
                        node --check wa_bridge/index.js && \
                        node --check wa_bridge/dashboard.js && \
                        /opt/venv/bin/python -m unittest discover -s tests -v"
                '''
            }
        }

        stage('Desplegar servicio') {
            steps {
                sh 'docker compose up -d --remove-orphans'
            }
        }

        stage('Verificar salud del panel') {
            steps {
                sh '''
                    set -e
                    URL="http://127.0.0.1:${DASHBOARD_PORT}/api/health"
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
            sh 'docker compose logs --tail=80 || true'
        }
    }
}

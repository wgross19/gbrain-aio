#!/command/with-contenv bash
# shellcheck shell=bash
# shellcheck disable=SC2312,SC2249 # intentional: log() masks return; case has no default
set -euo pipefail
rm -f -- /run/gbrain-aio-bootstrap-ready
rm -f -- /run/gbrain-aio-{cli.env,runtime.env,initdb,clients-ready,tls-ready,schema-ready,validated,created}

log() { printf '%s %s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$*" >&2; }

if [[ ! ${GBRAIN_ADMIN_BOOTSTRAP_TOKEN-} =~ ^[A-Za-z0-9_-]{32,}$ ]]; then
	log "Set the original valid admin bootstrap token before starting."
	exit 64
fi
if [[ -n ${BRAIN_GIT_PUSH_URL-} || -n ${BRAIN_GIT_PUSH_TOKEN-} ]]; then
	log "Automatic Git pushes retired. Review and publish selected files manually."
fi
unset BRAIN_GIT_PUSH_URL BRAIN_GIT_PUSH_TOKEN

# Keep the mount target stable. The saved database identifies its source.
install -d -m 0700 -o gbrain -g users /run/gbrain-aio
rm -f -- /run/gbrain-aio/{ready,scheduled,source,path,verified,backup-writer.json,awaiting-import}
SOURCE_PATH="/source/brain"
if [[ -L /source ]] || grep -q '^[^ ]* [^ ]* [^ ]* [^ ]* /source ' /proc/self/mountinfo; then
	log "Use the original document mount directly. Leave its container parent private."
	exit 64
fi
# Early templates used /my-brain. Do not change or copy the host directory.
if [[ -d /my-brain && -d ${SOURCE_PATH} && ! /my-brain -ef ${SOURCE_PATH} ]]; then
	log "Ambiguous brain mounts. Supply only the original one."
	exit 64
fi
if [[ -d /my-brain && ! -e ${SOURCE_PATH} && ! -L ${SOURCE_PATH} ]]; then
	mkdir -p /source
	ln -s /my-brain "${SOURCE_PATH}"
fi
# Resolve and validate the one effective OAuth origin before changing persistent
# storage. Use only this device's identity, never the first tailnet peer.
NETWORK="$(python3 -I /usr/local/lib/gbrain_storage.py network)"
IFS='|' read -r PUBLIC_URL TS_DERIVED_DNS_NAME TS_DERIVED_IP <<<"${NETWORK}"
export GBRAIN_PUBLIC_URL="${PUBLIC_URL}" TS_DERIVED_DNS_NAME TS_DERIVED_IP

# Validate every component together. Changing storage layout is an offline
# operation with the old image stopped and both backups verified.
AIO_APPDATA="$(python3 -I /usr/local/lib/gbrain_storage.py preflight)"
if [[ -n ${AIO_APPDATA} ]]; then
	POSTGRES_DATA="${AIO_APPDATA}/data/postgres"
	GBRAIN_HOME_DIR="${AIO_APPDATA}/gbrain-home"
	CADDY_CERTS="${AIO_APPDATA}/caddy"
	for account in postgres gbrain; do
		if ! gosu "${account}" /usr/bin/test -x "${AIO_APPDATA}"; then
			log "Appdata root must allow traversal by PostgreSQL and GBrain."
			exit 64
		fi
	done
else
	POSTGRES_DATA="/data/postgres"
	GBRAIN_HOME_DIR="/var/lib/gbrain"
	CADDY_CERTS="/config/caddy"
fi

# Read the legacy redirect as data. Never evaluate settings as shell code.
ENDPOINT="$(gosu gbrain python3 -I /usr/local/lib/gbrain_settings.py "${GBRAIN_HOME_DIR}")"
OLLAMA_URL="${ENDPOINT#*:}"
TOGETHER_KEY="${TOGETHER_API_KEY-}"
if [[ ${ENDPOINT%%:*} == 1 && -z ${TOGETHER_KEY} ]]; then
	TOGETHER_KEY=ollama
fi

for identifier in "${POSTGRES_USER:-gbrain}" "${POSTGRES_DB:-gbrain}"; do
	if [[ ! ${identifier} =~ ^[a-z_][a-z0-9_]{0,62}$ || ${identifier} == postgres || ${identifier} == pg_* || ${identifier} == template[01] ]]; then
		log "Invalid local PostgreSQL identifier."
		exit 64
	fi
done

if [[ ${GBRAIN_DB_HOST:-127.0.0.1} != 127.0.0.1 || ${GBRAIN_DB_PORT:-5432} != 5432 ]]; then
	log "Expected the original bundled PostgreSQL connection on 127.0.0.1:5432."
	exit 64
fi

if [[ ! -s ${POSTGRES_DATA}/PG_VERSION && (-n ${GBRAIN_EMBEDDING_MODEL-} || -n ${GBRAIN_EMBEDDING_DIMENSIONS-}) ]]; then
	log "Use EMBEDDING_MODEL and EMBEDDING_DIMENSIONS for initial setup. Remove native environment overrides."
	exit 64
fi

if [[ ! -s ${POSTGRES_DATA}/PG_VERSION && -n ${GBRAIN_DIRECT_DATABASE_URL-} && -z ${POSTGRES_PASSWORD-} ]]; then
	log "Remove the direct database override before generating a local password."
	exit 64
fi
umask 077
RT="$(mktemp /run/gbrain-aio-runtime.XXXXXXXX)"
trap 'rm -f -- "$RT"' EXIT
runtime() { printf '%s=%q\n' "$1" "$2"; }
# --- GBRAIN_EXTRA_ENV: env-only passthrough (closes the env-only gap) -------
# Comma-separated KEY=VALUE pairs appended to runtime.env. Allowlist-only:
# safety-critical gates stay out of reach of the catch-all.
EXTRA_ENV="${GBRAIN_EXTRA_ENV-}"
if [[ ${EXTRA_ENV} == *$'\n'* || ${EXTRA_ENV} == *$'\r'* ]]; then
	log "Use a single comma-separated line for GBRAIN_EXTRA_ENV."
	exit 64
fi
if [[ -n ${EXTRA_ENV} ]]; then
	IFS=',' read -ra _PAIRS <<<"${EXTRA_ENV}"
	for pair in "${_PAIRS[@]}"; do
		pair="${pair#"${pair%%[![:space:]]*}"}"
		pair="${pair%"${pair##*[![:space:]]}"}"
		[[ -z ${pair} ]] && continue
		KEY="${pair%%=*}"
		case "${KEY}" in
		GBRAIN_EMBEDDING_MULTIMODAL | GBRAIN_EMBEDDING_MULTIMODAL_MODEL | \
			GBRAIN_EMBEDDING_IMAGE_OCR | GBRAIN_EMBEDDING_IMAGE_OCR_MODEL | \
			GBRAIN_SEARCH_EXCLUDE | GBRAIN_SOURCE_BOOST | GBRAIN_CHAT_FALLBACK_CHAIN | \
			GBRAIN_BACKUP_CHECK | GBRAIN_BACKUP_CHECK_DAYS | GBRAIN_AUTOPILOT_LABEL | \
			GBRAIN_TRAJECTORY_REGRESSION_THRESHOLD | GBRAIN_EMBED_CONCURRENCY | \
			GBRAIN_RETRIEVAL_REFLEX_VOLUNTEER | GBRAIN_RETRIEVAL_REFLEX_WINDOW_TURNS) ;;
		*)
			log "error: GBRAIN_EXTRA_ENV refused an unknown setting"
			exit 64
			;;
		esac
		if [[ ${pair} =~ [[:space:]] ]]; then
			log "error: GBRAIN_EXTRA_ENV refused an entry containing whitespace"
			exit 64
		fi
		[[ ${pair} == *=* ]] || exit 64
		runtime "${KEY}" "${pair#*=}" >>"${RT}"
	done
fi
if [[ -s ${POSTGRES_DATA}/PG_VERSION ]]; then
	if ! gosu postgres /usr/bin/test -w "${POSTGRES_DATA}" || ! gosu gbrain /usr/bin/test -w "${GBRAIN_HOME_DIR}"; then
		log "Check existing database and home ownership. Preserve the original permissions."
		exit 64
	fi
else
	if [[ -d ${SOURCE_PATH} && ! -L ${SOURCE_PATH} ]]; then
		# Never interpret a failed listing as an empty document share.
		source_kind="$(python3 -I /usr/local/lib/gbrain_storage.py prepare-empty-source)"
		[[ ${source_kind} == empty || ${source_kind} == populated ]] || exit 64
		if [[ ${source_kind} == empty ]] && ! gosu gbrain /usr/bin/test -w "${SOURCE_PATH}"; then
			log "The new directory must be writable by UID 99, GID 100. Check the share permissions."
			exit 64
		fi
	fi
	install -d -m 0700 -o gbrain -g users "${GBRAIN_HOME_DIR}"
	install -d -m 0700 -o postgres -g postgres "${POSTGRES_DATA}"
	install -d -m 0755 "${CADDY_CERTS}/certs"
fi
if [[ -d ${SOURCE_PATH} ]]; then
	# Only the container's private parent holds the transient reservation.
	install -d -m 0700 -o gbrain -g users /source
	(umask 022 && git config --system --replace-all safe.directory "${SOURCE_PATH}")
fi

# shellcheck disable=SC1091
. /usr/local/lib/aio-credentials.sh
if [[ ${AIO_GENERATE_SECRETS:-false} == true || -e "${GBRAIN_HOME_DIR}/.aio-postgres" ]]; then
	POSTGRES_PASSWORD="$(aio_secret "${GBRAIN_HOME_DIR}/.aio-postgres" "${POSTGRES_PASSWORD-}" "${POSTGRES_DATA}" "${GBRAIN_HOME_DIR}/runtime.env" POSTGRES_PASSWORD)"
	export POSTGRES_PASSWORD
fi
if [[ -z ${POSTGRES_PASSWORD-} ]]; then
	log "error: POSTGRES_PASSWORD is required"
	exit 64
fi
case "${POSTGRES_PASSWORD}" in
*[!A-Za-z0-9]*)
	log "error: POSTGRES_PASSWORD must be alphanumeric (A-Za-z0-9)"
	exit 64
	;;
esac

ENCODED_URL="$(
	POSTGRES_USER="${POSTGRES_USER:-gbrain}" \
		POSTGRES_PASSWORD="${POSTGRES_PASSWORD}" \
		POSTGRES_DB="${POSTGRES_DB:-gbrain}" \
		GBRAIN_DB_HOST="${GBRAIN_DB_HOST:-127.0.0.1}" \
		GBRAIN_DB_PORT="${GBRAIN_DB_PORT:-5432}" \
		/usr/local/bin/gbrain-encode-url
)"

if [[ -n ${GBRAIN_DIRECT_DATABASE_URL-} && ${GBRAIN_DIRECT_DATABASE_URL} != "${ENCODED_URL}" ]]; then
	log "Direct database override conflicts with the bundled PostgreSQL instance."
	exit 64
fi
{
	runtime POSTGRES_PASSWORD "${POSTGRES_PASSWORD}"
	runtime DATABASE_URL "${ENCODED_URL}"
	runtime GBRAIN_DATABASE_URL "${ENCODED_URL}"
	# Pin the native DDL route and prevent a saved .env from changing the
	# embedding space. gbrain_schema checks explicit overrides against SQL.
	runtime GBRAIN_DIRECT_DATABASE_URL "${GBRAIN_DIRECT_DATABASE_URL-}"
	runtime GBRAIN_EMBEDDING_MODEL "${GBRAIN_EMBEDDING_MODEL-}"
	runtime GBRAIN_EMBEDDING_DIMENSIONS "${GBRAIN_EMBEDDING_DIMENSIONS-}"
	runtime GBRAIN_SELF_UPGRADE_MODE off
	runtime GBRAIN_HOME "${GBRAIN_HOME_DIR}"
	runtime PGDATA "${POSTGRES_DATA}"
	runtime CERT_DIR "${CADDY_CERTS}/certs"
	runtime AIO_APPDATA "${AIO_APPDATA-}"
	runtime GBRAIN_HTTP_PORT "${GBRAIN_HTTP_PORT:-3132}"
	runtime GBRAIN_HTTP_BIND "${GBRAIN_HTTP_BIND:-127.0.0.1}"
	runtime GBRAIN_LAN_BIND "${GBRAIN_LAN_BIND?}"
	runtime OLLAMA_BASE_URL "${OLLAMA_URL}"
	runtime OLLAMA_API_KEY "${OLLAMA_API_KEY-}"
	runtime GBRAIN_PUBLIC_URL "${PUBLIC_URL}"
	runtime CHAT_PROVIDER "${CHAT_PROVIDER-}"
	runtime CHAT_MODEL "${CHAT_MODEL-}"
	runtime TOGETHER_API_KEY "${TOGETHER_KEY}"
	runtime EMBEDDING_MODEL "${EMBEDDING_MODEL-}"
	runtime EMBEDDING_DIMENSIONS "${EMBEDDING_DIMENSIONS-}"
	runtime SCHEMA_PACK "${SCHEMA_PACK-}"
	runtime AUTOPILOT_INTERVAL "${AUTOPILOT_INTERVAL:-1800}"
	runtime DREAM_AT "${DREAM_AT:-02:00}"
	runtime DOCTOR_DAY "${DOCTOR_DAY:-monday}"
	runtime DOCTOR_AT "${DOCTOR_AT:-06:00}"
	runtime TS_SOCKET "${TS_SOCKET:-/var/run/tailscale/tailscaled.sock}"
	runtime TS_DERIVED_DNS_NAME "${TS_DERIVED_DNS_NAME-}"
	runtime TS_DERIVED_IP "${TS_DERIVED_IP-}"
	runtime CERT_EXTRA_DNS "${CERT_EXTRA_DNS-}"
	runtime CERT_EXTRA_IPS "${CERT_EXTRA_IPS-}"
	runtime GBRAIN_EXTRA_CONFIG "${GBRAIN_EXTRA_CONFIG-}"
} >>"${RT}"

# Keep the installed settings intact until the database and TLS checks pass.
mv -fT "${RT}" /run/gbrain-aio-runtime.env
install -o gbrain -g users -m 0400 /run/gbrain-aio-runtime.env /run/gbrain-aio-cli.env
: >/run/gbrain-aio-bootstrap-ready

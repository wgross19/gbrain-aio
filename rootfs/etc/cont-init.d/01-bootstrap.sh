#!/command/with-contenv bash
# shellcheck shell=bash
# shellcheck disable=SC2312,SC2249 # intentional: log() masks return; case has no default
set -euo pipefail
rm -f -- /run/gbrain-aio-bootstrap-ready /run/gbrain-aio-runtime.env

log() { printf '%s %s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$*" >&2; }

# Keep the mount target stable. The saved database identifies its source.
install -d -m 0700 -o gbrain -g users /run/gbrain-aio
rm -f -- /run/gbrain-aio/{ready,scheduled,source,path}
SOURCE_PATH="/source/brain"
# Early templates used /my-brain. Do not change or copy the host directory.
if [[ -d /my-brain && -d ${SOURCE_PATH} && ! /my-brain -ef ${SOURCE_PATH} ]]; then
	log "Ambiguous brain mounts. Supply only the original one."
	exit 64
fi
if [[ -d /my-brain && ! -e ${SOURCE_PATH} && ! -L ${SOURCE_PATH} ]]; then
	mkdir -p /source
	ln -s /my-brain "${SOURCE_PATH}"
fi
# shellcheck disable=SC1091
. /usr/local/lib/aio-layout.sh
# --- Single appdata root: AIO_APPDATA (container path of the one host mount) --
# Defaults preserve the legacy split layout when AIO_APPDATA is not set.
AIO_APPDATA="${AIO_APPDATA-}"
if [[ -z ${AIO_APPDATA} ]]; then
	AIO_APPDATA="$(select_layout /data/aio /data/postgres)"
fi
if [[ -n ${AIO_APPDATA} ]]; then
	POSTGRES_DATA="${AIO_APPDATA}/data/postgres"
	GBRAIN_HOME_DIR="${AIO_APPDATA}/gbrain-home"
	CADDY_CERTS="${AIO_APPDATA}/caddy"
	# Copy through staging while migrating gbrain-home, PostgreSQL and TLS.
	if [[ ! -e ${POSTGRES_DATA}/PG_VERSION ]]; then
		validate_cluster /data/postgres
	fi
	adopt_tree /var/lib/gbrain "${GBRAIN_HOME_DIR}" .gbrain
	adopt_tree /data/postgres "${POSTGRES_DATA}" PG_VERSION
	adopt_tree /config/caddy "${CADDY_CERTS}" certs/cert.pem
else
	POSTGRES_DATA="/data/postgres"
	GBRAIN_HOME_DIR="/var/lib/gbrain"
	CADDY_CERTS="/config/caddy"
fi

validate_cluster "${POSTGRES_DATA}"
if [[ -e ${GBRAIN_HOME_DIR}/.gbrain/config.json && ! -s ${POSTGRES_DATA}/PG_VERSION ]]; then
	log "GBrain home exists without its PostgreSQL cluster. Restore matching storage."
	exit 64
fi
install -d -m 0755 "${GBRAIN_HOME_DIR}" "${POSTGRES_DATA}" /run/postgresql "${CADDY_CERTS}/certs"
chown -R postgres:postgres "${POSTGRES_DATA}" /run/postgresql
chown -R gbrain:users "${GBRAIN_HOME_DIR}"
if [[ -d ${SOURCE_PATH} ]]; then
	BRAIN_UID="${BRAIN_UID:-99}"
	BRAIN_GID="${BRAIN_GID:-100}"
	case "${BRAIN_UID}${BRAIN_GID}" in
	*[!0-9]*)
		log "error: BRAIN_UID/BRAIN_GID must be numeric"
		exit 64
		;;
	esac
	# The parent contains GBrain's private writer reservation. Give it to
	# the service account, never recursively change a populated library.
	install -d -m 0700 -o gbrain -g users /source
	if [[ ! -L ${SOURCE_PATH} && -z $(find "${SOURCE_PATH}" -mindepth 1 -maxdepth 1 -print -quit) ]]; then
		chown "${BRAIN_UID}:${BRAIN_GID}" "${SOURCE_PATH}"
	fi
	git config --system --replace-all safe.directory "${SOURCE_PATH}"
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

for identifier in "${POSTGRES_USER:-gbrain}" "${POSTGRES_DB:-gbrain}"; do
	if [[ ! ${identifier} =~ ^[a-z_][a-z0-9_]{0,62}$ ]]; then
		log "Invalid local PostgreSQL identifier."
		exit 64
	fi
done

ENCODED_URL="$(
	POSTGRES_USER="${POSTGRES_USER:-gbrain}" \
		POSTGRES_PASSWORD="${POSTGRES_PASSWORD}" \
		POSTGRES_DB="${POSTGRES_DB:-gbrain}" \
		GBRAIN_DB_HOST="${GBRAIN_DB_HOST:-127.0.0.1}" \
		GBRAIN_DB_PORT="${GBRAIN_DB_PORT:-5432}" \
		/usr/local/bin/gbrain-encode-url
)"

# --- Single origin: PUBLIC_URL derived from LAN_BIND unless overridden ------
# LAN_BIND is the only required network input; it also feeds the cert SAN.
if [[ -z ${GBRAIN_LAN_BIND-} ]]; then
	log "error: GBRAIN_LAN_BIND is required (Unraid host LAN IP)"
	exit 64
fi
case "${GBRAIN_LAN_BIND}" in
*[!0-9.]*)
	log "error: GBRAIN_LAN_BIND must be an IPv4 address"
	exit 64
	;;
esac
PUBLIC_URL="${GBRAIN_PUBLIC_URL-}"
if [[ -z ${PUBLIC_URL} ]]; then
	# Tailnet auto-derivation (TS_PUBLIC_URL=auto|off|<url>):
	#   auto (default when a tailscaled socket exists): use the MagicDNS name.
	#   off: keep the LAN origin. <url>: explicit origin wins.
	TS_SOCKET="${TS_SOCKET:-/var/run/tailscale/tailscaled.sock}"
	TS_POLICY="${TS_PUBLIC_URL-}"
	if [[ -S ${TS_SOCKET} ]]; then
		TS_POLICY="${TS_POLICY:-auto}"
	fi
	TS_NAME=""
	TS_IP=""
	if [[ ${TS_POLICY} == auto ]]; then
		for _ in $(seq 1 30); do
			TS_JSON="$(tailscale status --json 2>/dev/null || true)"
			TS_NAME="$(printf '%s' "${TS_JSON}" | sed -n 's/.*"DNSName": *"\([^"]*\)".*/\1/p' | head -1 || true)"
			[[ -n ${TS_NAME} ]] && break
			sleep 1
		done
		TS_IP="$(printf '%s' "${TS_JSON-}" | sed -n 's/.*"TailscaleIPs": *\[\s*"\([^"]*\)".*/\1/p' | head -1 || true)"
		if [[ -n ${TS_NAME} ]]; then
			PUBLIC_URL="https://${TS_NAME}:${GBRAIN_HTTP_PORT:-3132}"
			log "tailscale detected; public URL derived from MagicDNS name"
		fi
	elif [[ ${TS_POLICY} != off && -n ${TS_POLICY} ]]; then
		PUBLIC_URL="${TS_POLICY}"
	fi
	if [[ -z ${PUBLIC_URL} ]]; then
		PUBLIC_URL="https://${GBRAIN_LAN_BIND}:${GBRAIN_HTTP_PORT:-3132}"
	fi
fi
export TS_DERIVED_DNS_NAME="${TS_NAME-}"
export TS_DERIVED_IP="${TS_IP-}"

# Read the legacy redirect as data. Never evaluate settings as shell code.
ENDPOINT="$(gosu gbrain python3 -I /usr/local/lib/gbrain_settings.py "${GBRAIN_HOME_DIR}")"
OLLAMA_URL="${ENDPOINT#*:}"
TOGETHER_KEY="${TOGETHER_API_KEY-}"
if [[ ${ENDPOINT%%:*} == 1 && -z ${TOGETHER_KEY} ]]; then
	TOGETHER_KEY=ollama
fi

umask 077
RT="$(mktemp /run/gbrain-aio-runtime.XXXXXXXX)"
trap 'rm -f -- "$RT"' EXIT
runtime() { printf '%s=%q\n' "$1" "$2"; }
{
	runtime POSTGRES_PASSWORD "${POSTGRES_PASSWORD}"
	runtime DATABASE_URL "${ENCODED_URL}"
	runtime GBRAIN_DATABASE_URL "${ENCODED_URL}"
	runtime GBRAIN_HOME "${GBRAIN_HOME_DIR}"
	runtime PGDATA "${POSTGRES_DATA}"
	runtime CERT_DIR "${CADDY_CERTS}/certs"
	runtime AIO_APPDATA "${AIO_APPDATA-}"
	runtime GBRAIN_HTTP_PORT "${GBRAIN_HTTP_PORT:-3131}"
	runtime GBRAIN_HTTP_BIND "${GBRAIN_HTTP_BIND:-127.0.0.1}"
	runtime GBRAIN_LAN_BIND "${GBRAIN_LAN_BIND}"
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
} >"${RT}"

# --- GBRAIN_EXTRA_ENV: env-only passthrough (closes the env-only gap) -------
# Comma-separated KEY=VALUE pairs appended to runtime.env. Allowlist-only:
# safety-critical gates stay out of reach of the catch-all.
EXTRA_ENV="${GBRAIN_EXTRA_ENV-}"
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
			log "error: GBRAIN_EXTRA_ENV refused '${KEY}' (not on the allowlist)"
			exit 64
			;;
		esac
		if [[ ${pair} =~ [[:space:]] ]]; then
			log "error: GBRAIN_EXTRA_ENV refused (contains whitespace): ${KEY}"
			exit 64
		fi
		[[ ${pair} == *=* ]] || exit 64
		runtime "${KEY}" "${pair#*=}" >>"${RT}"
	done
fi
# Root services use only this root-owned copy. Keep the existing persistent
# file for CLI invocations, diagnostics and compatibility with older images.
mv -fT "${RT}" /run/gbrain-aio-runtime.env
install -o gbrain -g users -m 0600 /run/gbrain-aio-runtime.env "${GBRAIN_HOME_DIR}/runtime.env"
log "runtime env written (password not logged)"
: >/run/gbrain-aio-bootstrap-ready

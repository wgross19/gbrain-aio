#!/command/with-contenv bash
# shellcheck shell=bash
# shellcheck disable=SC2312,SC2034,SC2249 # intentional: log() masks return; loop var; case has no default
# Shared helpers for gbrain-aio first-boot and s6 services.
# S6_KEEP_ENV preserves Docker settings. Recover the layout selected at bootstrap.
if [[ -z ${AIO_APPDATA-} && -f /data/aio/data/postgres/PG_VERSION ]]; then
	export AIO_APPDATA=/data/aio
fi

log() { printf '%s %s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$*" >&2; }

load_runtime() {
	local key
	unset BRAIN_GIT_PUSH_URL BRAIN_GIT_PUSH_TOKEN
	# Block inherited libpq host, service, option and credential overrides.
	for key in "${!PG@}"; do unset "${key}"; done
	[[ -f /run/gbrain-aio-bootstrap-ready ]] || return 1
	set -a
	# shellcheck disable=SC1090,SC1091
	. "$(aio_runtime_env)"
	set +a
	# Service and setup invocations operate on this bundled host. Never
	# select a mounted brain by the process working directory.
	export GBRAIN_BRAIN_ID=host
}
source_name() {
	local name ready
	[[ -f /run/gbrain-aio/source && ! -L /run/gbrain-aio/source ]] || return 1
	[[ -f /run/gbrain-aio/ready && ! -L /run/gbrain-aio/ready ]] || return 1
	name="$(cat /run/gbrain-aio/source)" || return 1
	ready="$(cat /run/gbrain-aio/ready)" || return 1
	[[ ${name} =~ ^[a-z0-9]([a-z0-9-]{0,30}[a-z0-9])?$ && ${name} == "${ready}" ]] || return 1
	printf '%s' "${name}"
}

source_path() {
	case "$(cat /run/gbrain-aio/path)" in
	/my-brain) printf '/my-brain' ;;
	/source/brain) printf '/source/brain' ;;
	*) return 1 ;;
	esac
}

dream_at() {
	printf '%s' "${DREAM_AT:-02:00}"
}

doctor_day() {
	printf '%s' "${DOCTOR_DAY:-monday}"
}

doctor_at() {
	printf '%s' "${DOCTOR_AT:-06:00}"
}

# gbrain home derived: AIO_APPDATA wins (single-root), then GBRAIN_HOME
# (runtime.env value), then the Dockerfile-baked legacy default.
aio_home() {
	if [[ -n ${AIO_APPDATA-} ]]; then
		printf '%s' "${AIO_APPDATA}/gbrain-home"
	else
		printf '%s' "${GBRAIN_HOME:-/var/lib/gbrain}"
	fi
}

aio_runtime_env() {
	if [[ ${EUID} == 0 ]]; then
		printf '/run/gbrain-aio-runtime.env'
	else
		printf '/run/gbrain-aio-cli.env'
	fi
}

config_json() {
	printf '%s' "$(aio_home)/.gbrain/config.json"
}

is_on() {
	case "${1-}" in
	1 | true | TRUE | yes | YES | on | ON) return 0 ;;
	*) return 1 ;;
	esac
}

wait_postgres() {
	local i
	for i in $(seq 1 60); do
		if gosu postgres env -i PATH=/usr/bin:/bin /usr/lib/postgresql/17/bin/pg_isready -h /run/postgresql -p 5432 -U postgres -d postgres >/dev/null 2>&1; then
			return 0
		fi
		sleep 1
	done
	log "postgres did not become ready"
	return 1
}

wait_vector() {
	local db i
	db="${POSTGRES_DB:-gbrain}"
	for i in $(seq 1 90); do
		if gosu postgres env -i PATH=/usr/bin:/bin /usr/lib/postgresql/17/bin/psql -Xw -h /run/postgresql -p 5432 -U postgres -d "${db}" -tAc "SELECT 1 FROM pg_extension WHERE extname='vector'" 2>/dev/null | grep -qx 1; then
			return 0
		fi
		sleep 1
	done
	log "vector extension did not become ready"
	return 1
}

wait_config() {
	local i
	for i in $(seq 1 180); do
		if [[ -s /run/gbrain-aio/ready && -f "$(config_json)" ]]; then
			return 0
		fi
		sleep 1
	done
	log "waiting for GBrain setup or writer recovery"
	return 1
}

gbrain_as() {
	gosu gbrain env HOME="${GBRAIN_HOME:-/var/lib/gbrain}" "$@"
}

wait_background() {
	wait_config
	if [[ ! -f /run/gbrain-aio/scheduled || -L /run/gbrain-aio/scheduled ]]; then
		exec sleep infinity
	fi
	until [[ -f /run/gbrain-aio/verified && ! -L /run/gbrain-aio/verified ]]; do sleep 2; done
	[[ ! -e /run/gbrain-aio/awaiting-import && ! -L /run/gbrain-aio/awaiting-import ]] || return 1
	[[ -f /run/gbrain-aio/scheduled && ! -L /run/gbrain-aio/scheduled ]] || return 1
	source_name >/dev/null || return 1
}

wait_scheduled() {
	wait_background
	GBRAIN_SOURCE="$(source_name)"
	export GBRAIN_SOURCE
}

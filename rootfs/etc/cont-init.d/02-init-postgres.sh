#!/command/with-contenv bash
# shellcheck shell=bash
# shellcheck disable=SC2312 # intentional: log() masks return
# S6_KEEP_ENV preserves Docker settings. Recover the layout selected at bootstrap.
if [ -z "${AIO_APPDATA:-}" ] && [ -f /data/aio/data/postgres/PG_VERSION ]; then
	export AIO_APPDATA=/data/aio
fi
set -euo pipefail
# s6 can continue other legacy init scripts after a bootstrap error.
if [[ ! -f /run/gbrain-aio-bootstrap-ready ]]; then
	echo "Bootstrap incomplete. Check the earlier configuration error. Storage initialization skipped." >&2
	exit 64
fi

log() { printf '%s %s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$*" >&2; }

# runtime.env (written by 01-bootstrap) carries the derived PGDATA/CERT_DIR/GBRAIN_HOME
if [[ -n ${AIO_APPDATA-} ]]; then
	RT="${AIO_APPDATA}/gbrain-home/runtime.env"
else
	RT="${GBRAIN_HOME:-/var/lib/gbrain}/runtime.env"
fi
if [[ -f ${RT} ]]; then
	set -a
	# shellcheck disable=SC1090,SC1091
	. "${RT}"
	set +a
fi

PGDATA="${PGDATA:-/data/postgres}"
# runtime.env (written by bootstrap) carries the derived PGDATA when AIO_APPDATA is set
install -d -m 0700 "${PGDATA}"
install -d -m 2775 /run/postgresql
chown -R postgres:postgres "${PGDATA}" /run/postgresql

if [[ ! -s "${PGDATA}/PG_VERSION" ]]; then
	log "initializing empty PostgreSQL data dir"
	# Pin UTF8 + locale C: gbrain v0.60+ migrations and text functions assume a
	# UTF8 cluster. Locale C + UTF8 is the deterministic pair on this image.
	# A LANG=C host used to produce SQL_ASCII clusters, which mangles multibyte
	# text in translate()/lower() pipelines and breaks fingerprint migrations.
	gosu postgres /usr/lib/postgresql/17/bin/initdb -D "${PGDATA}" --auth-local=peer --auth-host=scram-sha-256 --username=postgres --encoding=UTF8 --locale=C
fi

install -d -m 0755 "${PGDATA}/conf.d"
cat >"${PGDATA}/conf.d/aio.conf" <<'EOF'
listen_addresses = '127.0.0.1'
port = 5432
unix_socket_directories = '/run/postgresql'
EOF
chown -R postgres:postgres "${PGDATA}/conf.d"

if ! grep -q "include_dir = 'conf.d'" "${PGDATA}/postgresql.conf"; then
	printf "\ninclude_dir = 'conf.d'\n" >>"${PGDATA}/postgresql.conf"
fi

log "postgres data dir ready"

#!/command/with-contenv bash
# shellcheck shell=bash
set -euo pipefail
if [[ ! -f /run/gbrain-aio-bootstrap-ready ]]; then
	echo "Bootstrap incomplete. TLS initialization skipped." >&2
	exit 64
fi
# shellcheck disable=SC1091
. /usr/local/lib/gbrain-aio-lib.sh
load_runtime
trap 'rm -f -- /run/gbrain-aio-bootstrap-ready' ERR
umask 077
python3 -I /usr/local/lib/gbrain_storage.py tls
: >/run/gbrain-aio-tls-ready
log "TLS certificate and private key verified"

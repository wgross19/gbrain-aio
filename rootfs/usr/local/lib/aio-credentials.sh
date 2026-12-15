#!/usr/bin/env bash
# Bootstrap only. Use a separate file per internal secret and never log values.
aio_secret() {
	local path="$1" supplied="$2" cluster="$3" runtime="$4" key="$5" stored="" tmp=""
	if [[ -L ${path} || -L ${runtime} ]]; then
		echo "Verify the credential file location before starting." >&2
		return 64
	fi
	if [[ -f ${path} ]]; then
		stored="$(cat "${path}")" || return 64
		if [[ ! ${stored} =~ ^[A-Za-z0-9_-]{32,255}$ ]]; then
			echo "Invalid persisted credential. Restore its backup." >&2
			return 64
		fi
		if [[ -n ${supplied} && ${supplied} != "${stored}" ]]; then
			echo "Credential override conflicts with stored value. Restore the matching settings." >&2
			return 64
		fi
		printf '%s' "${stored}"
		return 0
	fi
	if [[ -n ${supplied} ]]; then
		printf '%s' "${supplied}"
		return 0
	fi
	# Old Honcho images kept the generated JWT in runtime.env. Read data only.
	if [[ ${key} == AUTH_JWT_SECRET && -f ${runtime} ]]; then
		stored="$(sed -n 's/^AUTH_JWT_SECRET=//p' "${runtime}")"
		if [[ ! ${stored} =~ ^[A-Za-z0-9_-]{32,255}$ ]]; then
			echo "Existing signing key unavailable. Restore runtime.env or supply the original JWT secret." >&2
			return 64
		fi
	elif [[ -e ${runtime} || -e ${cluster}/PG_VERSION || ! -d ${cluster} ]]; then
		echo "Existing state needs its original credentials. Restore appdata and the saved template." >&2
		return 64
	else
		local entry
		for entry in "${cluster}"/* "${cluster}"/.[!.]* "${cluster}"/..?*; do
			if [[ -e ${entry} || -L ${entry} ]]; then
				echo "Database directory is not empty. Refusing credential generation." >&2
				return 64
			fi
		done
		stored="$(od -An -N32 -tx1 /dev/urandom)" || return 1
		stored="${stored//[[:space:]]/}"
		[[ ${#stored} == 64 ]] || return 1
	fi
	tmp="$(mktemp "${path}.XXXXXXXX")" || return 1
	if ! chmod 600 "${tmp}" || ! printf '%s\n' "${stored}" >"${tmp}" || ! ln "${tmp}" "${path}"; then
		rm -f "${tmp}"
		echo "Could not save credentials atomically. Verify storage permissions and hard link support." >&2
		return 1
	fi
	rm -f "${tmp}"
	printf '%s' "${stored}"
}

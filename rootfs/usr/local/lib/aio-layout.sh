#!/usr/bin/env bash
# Only called before postgres starts. All arguments come from the bootstrap.
# Never merge into a partially populated destination.
adopt_tree() {
	local old="$1" new="$2" marker="$3" stage
	if [[ -L ${new} || -L ${old} ]]; then
		echo "Storage root is a symlink. Verify mount mappings before upgrading." >&2
		return 64
	fi
	if [[ -e ${new}/${marker} ]]; then
		return 0
	fi
	if [[ ! -e ${old}/${marker} ]]; then
		return 0
	fi
	if [[ -e ${new} ]]; then
		rmdir "${new}" 2>/dev/null || {
			echo "Incomplete storage destination. Preserve both locations and restore from a verified backup." >&2
			return 64
		}
	fi
	mkdir -p "$(dirname "${new}")" || return 1
	stage="$(mktemp -d "${new}.adopting.XXXXXXXX")" || return 1
	if ! cp -a "${old}/." "${stage}/" || [[ ! -e ${stage}/${marker} ]]; then
		echo "Storage copy incomplete. Source preserved. Check free space before retrying." >&2
		return 1
	fi
	# Both paths share a parent filesystem. Never publish a failed copy.
	if [[ -e ${new} || -L ${new} ]]; then
		echo "Destination appeared during adoption. Stop concurrent writers." >&2
		return 1
	fi
	mv "${stage}" "${new}" || return 1
}

# Called before initdb. Avoid initializing a blank cluster over partial state.
validate_cluster() {
	local dir="$1" major
	if [[ -L ${dir} ]]; then
		echo "Verify the PostgreSQL directory mapping." >&2
		return 64
	fi
	if [[ -e ${dir}/PG_VERSION ]]; then
		major="$(cat "${dir}/PG_VERSION")" || return 64
		if [[ ! -s ${dir}/PG_VERSION || ${major} != 17 || ! -s ${dir}/global/pg_control ]]; then
			echo "PostgreSQL data incomplete or incompatible. Restore the matching version and verify the backup." >&2
			return 64
		fi
	elif [[ -d ${dir} ]]; then
		local entry
		for entry in "${dir}"/* "${dir}"/.[!.]* "${dir}"/..?*; do
			if [[ -e ${entry} || -L ${entry} ]]; then
				echo "Missing PG_VERSION in a populated directory. Refusing initdb." >&2
				return 64
			fi
		done
	fi
}

select_layout() {
	local root="$1" split="$2"
	if [[ -s ${root}/data/postgres/PG_VERSION && -s ${split}/PG_VERSION ]]; then
		echo "Two database clusters detected. Check Appdata Mode before starting." >&2
		return 64
	fi
	if [[ -e ${root}/data/postgres/PG_VERSION ]]; then
		validate_cluster "${root}/data/postgres" || return 64
		printf '%s' "${root}"
	elif [[ -d ${root}/data/postgres || -e ${root}/gbrain-home/runtime.env ]]; then
		echo "Incomplete consolidated appdata. Verify your backup before starting." >&2
		return 64
	else
		validate_cluster "${split}" || return 64
	fi
}

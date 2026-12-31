"""Require the original database and native embedding identity before startup."""

import hashlib
import json
import os
import sys
from pathlib import Path

from gbrain_settings import SetupError
from gbrain_setup import command, home, read, require, save, sql

SCHEMA_ERROR = (
    "Unsupported GBrain schema. Start the matching image on a separate recovery copy."
)
MODEL_ERROR = "Embedding model or dimensions differ. Review the native embedding migration status."
ACCESS_ERROR = (
    "Check the original PostgreSQL role, password, database and pgvector installation."
)


def cli(*args, **options):
    # Run only the two fixed native preflight commands allowed by command().
    # The interactive launcher remains closed until validation succeeds.
    return command("bun", "run", "/opt/gbrain/src/cli.ts", *args, **options)


def database():
    # Use the same TCP credentials as the service. A local peer connection
    # as postgres would not prove the application can authenticate.
    require(
        sql("""SELECT pg_get_userbyid(datdba) = current_user
               AND current_setting('server_encoding') = 'UTF8'
               AND current_setting('server_version_num')::integer / 10000 = 17
               AND inet_server_addr() = '127.0.0.1'::inet
               AND EXISTS (SELECT FROM pg_extension WHERE extname='vector')
               FROM pg_database WHERE datname = current_database()""") == "t",
        ACCESS_ERROR,
    )


def check_embedding(config, snapshot, env):
    """Check saved choices, never compare a legacy install with new template defaults."""
    model, dims = snapshot.get("model"), snapshot.get("dims")
    require(
        not snapshot["in_progress"]
        and not snapshot["conflict"]
        and dims
        and dims == str(snapshot["physical"])
        and snapshot["physical"] > 0,
        MODEL_ERROR,
    )
    if config.get("embedding_disabled") is True:
        # --no-embedding retains a native placeholder column. It is not
        # permission to contact the placeholder provider.
        require(
            (
                not snapshot["has_vectors"]
                or (
                    config.get("embedding_model") == model
                    and config.get("embedding_dimensions") == snapshot["physical"]
                )
            )
            and not env.get("GBRAIN_EMBEDDING_MODEL")
            and not env.get("GBRAIN_EMBEDDING_DIMENSIONS"),
            MODEL_ERROR,
        )
        return
    require(
        model
        and config.get("embedding_model") == model
        and config.get("embedding_dimensions") == snapshot["physical"]
        and (env.get("GBRAIN_EMBEDDING_MODEL") or model) == model
        and (env.get("GBRAIN_EMBEDDING_DIMENSIONS") or dims) == dims,
        MODEL_ERROR,
    )


def snapshot():
    return json.loads(sql("""
        WITH saved AS (SELECT
           (SELECT value FROM public.config WHERE key='embedding_model') AS model,
           (SELECT value FROM public.config WHERE key='embedding_dimensions') AS dims)
        SELECT json_build_object(
          'model',model,'dims',dims,
          'extension',(SELECT extversion FROM pg_extension WHERE extname='vector'),
          'has_vectors',EXISTS(SELECT FROM public.content_chunks WHERE embedding IS NOT NULL),
          'in_progress', EXISTS(SELECT FROM public.config WHERE key='embedding_migration.state' AND nullif(value,'') IS NOT NULL),
          'physical',(SELECT atttypmod FROM pg_attribute WHERE
            attrelid='public.content_chunks'::regclass AND attname='embedding' AND NOT attisdropped),
          'conflict',EXISTS(SELECT FROM public.pages WHERE embedding_signature IS NOT NULL
            AND embedding_signature IS DISTINCT FROM saved.model || ':' || saved.dims)
            OR EXISTS(SELECT FROM public.content_chunks WHERE embedding IS NOT NULL
              AND content_chunks.model IS DISTINCT FROM saved.model),
          'source_paths',COALESCE((SELECT json_agg(local_path ORDER BY id)
              FROM public.sources WHERE local_path IS NOT NULL), '[]'::json),
          'needs_mount',EXISTS(SELECT FROM public.sources WHERE local_path IN ('/my-brain','/source/brain')),
          'needs_legacy',EXISTS(SELECT FROM public.sources WHERE local_path='/my-brain')
        ) FROM saved
    """))


def validate_sources(paths):
    # Records can contain absolute names under the original GBrain home.
    # A complete copy at a different layout can answer SQL and MCP reads
    # even while its writer still addresses the old directory.
    message = (
        "Stored source path is unavailable. Restore the original layout and mounts."
    )
    require(isinstance(paths, list), message)
    seen = set()
    for raw in paths:
        require(isinstance(raw, str) and raw, message)
        path = Path(raw)
        require(path.is_absolute() and ".." not in path.parts, message)
        if "/.gbrain/content/" in raw:
            require(path.is_relative_to(home() / "content"), message)
        target = path.resolve()
        require(
            path.is_dir()
            and target not in seen
            and (
                target == path
                or (path == Path("/source/brain") and target == Path("/my-brain"))
            ),
            message,
        )
        seen.add(target)


def current_schema():
    result = sql("SELECT value FROM public.config WHERE key='version'")
    require(result.isdigit() and int(result) >= 294, SCHEMA_ERROR)
    return int(result)


def release():
    # Read the installed payload, never a saved environment variable. A
    # schema number alone cannot distinguish two consecutive GBrain builds.
    version = Path("/opt/gbrain/VERSION").read_text(encoding="ascii").strip()
    numbers = version.split(".")
    require(
        len(numbers) == 4 and all(piece.isdigit() for piece in numbers), SCHEMA_ERROR
    )
    return version


def runtime_matches(version):
    receipt = home() / "aio-runtime.json"
    return os.path.lexists(receipt) and read(receipt) == {
        "native": release(),
        "schema": version,
    }


def ensure_no_migration():
    marker = home() / "aio-migration.json"
    require(
        not os.path.lexists(marker),
        "Unfinished schema migration. Restore a verified recovery copy before restarting.",
    )
    return marker


def record_runtime():
    ensure_no_migration()
    # Only after native setup has returned successfully. Replacing a
    # container on the same release can resume that release's own work.
    version = current_schema()
    # The HTTP listener itself can consume a pending embedding. Refuse an
    # unverified route before starting it, even behind the closed proxy.
    from gbrain_setup import HELD, RUN, UNVERIFIED, private_record, retry_endpoint

    if (
        os.path.lexists(RUN / "awaiting-import")
        and read(home() / "aio-status.json") == HELD
    ):
        pending = sql(EMBEDDING_CHECK)
        require(pending in ("t", "f"), MODEL_ERROR)
        if pending == "t":
            endpoint = retry_endpoint()
            # An interrupted recovery must not send pending work to a
            # different provider, even when both addresses are local.
            path = home() / UNVERIFIED
            if os.path.lexists(path):
                prior, _ = private_record(path)
                require(
                    prior["route"] == hashlib.sha256(endpoint.encode()).hexdigest(),
                    "Restore the original Ollama endpoint before retrying pending work.",
                )
    if not runtime_matches(version):
        save(home() / "aio-runtime.json", {"native": release(), "schema": version})


QUIET_OTHER = """NOT EXISTS (
                   SELECT FROM public.persistence_requests
                   WHERE state IN ('queued','deferred','running','recovering')
                       OR recovery IS NOT NULL)
               AND NOT EXISTS (
                   SELECT FROM public.persistence_topology_changes
                   WHERE state='recovering' OR recovery IS NOT NULL)
               AND NOT EXISTS (
                   SELECT FROM public.persistence_worktree_refreshes
                   WHERE state NOT IN ('completed','aborted'))
               AND NOT EXISTS (
                   SELECT FROM public.persistence_worktrees WHERE state <> 'active')
               AND NOT EXISTS (SELECT FROM public.page_projection_jobs)"""
OPEN_EFFECT = """state IN ('queued','running') OR recovery IS NOT NULL
                     OR (state='failed' AND kind IN ('git','embedding')
                         AND NOT (data ? 'settled')
                         AND data @> '{"parked":[{"error_code":"withdrawal_mirror_failed"}]}'::jsonb)"""


# Only the current, single-page write can extend the historical retry.
# Bind revision and page to the receipt, even if a slug is later reused.
MATCH_EFFECT = """
    e.recovery IS NULL AND e.kind IN ('git','links','embedding','facts-backstop')
    AND EXISTS (
        SELECT FROM public.persistence_requests r
        JOIN public.sources s ON s.id=r.source_id AND s.incarnation=r.source_incarnation
        JOIN public.persistence_source_bindings b ON b.source_id=s.id
            AND b.source_incarnation=s.incarnation AND b.worktree_id=r.worktree_id
        WHERE r.id=e.request_id AND r.source_id='my-brain'
          AND e.source_id=r.source_id AND e.source_incarnation=r.source_incarnation
          AND e.worktree_id=r.worktree_id AND r.state='committed' AND r.recovery IS NULL
          AND (e.kind IN ('git','links') OR (
              r.operation='put_page' AND r.slug=e.data->>'slug'
              AND NOT (e.data ?| ARRAY['source_scan','targets','parked'])
              AND (e.kind='embedding' OR e.data->>'visibility'='private')
              AND EXISTS (SELECT FROM public.pages p WHERE p.source_id=e.source_id
                  AND p.slug=r.slug AND p.deleted_at IS NULL
                  AND to_jsonb(p.id)=e.data->'page_id' AND p.knowledge_revision=e.revision))))
"""
EFFECT_KEYS = """json_agg(CASE WHEN e.kind IN ('git','links')
    THEN json_build_array(e.id,e.request_id,e.kind)
    ELSE json_build_array(e.id,e.request_id,e.kind,e.revision,e.data->'page_id')
    END ORDER BY e.id)"""

# A completed embedding effect can also mean "skipped". Check actual vectors.
# A facts effect completes on durable handoff. The worker stays paused.
VERIFIED_OUTCOME = """
    AND CASE e.kind
    WHEN 'embedding' THEN e.outcome='{}'::jsonb AND EXISTS (
        SELECT FROM public.pages p JOIN public.content_chunks c ON c.page_id=p.id
        WHERE to_jsonb(p.id)=e.data->'page_id' AND p.source_id=e.source_id
          AND p.slug=e.data->>'slug' AND p.knowledge_revision=e.revision
          AND c.retired_generation IS NULL AND c.modality='text'
        GROUP BY p.id
        HAVING bool_and((c.embedding IS NOT NULL AND c.embedded_at IS NOT NULL
          AND c.embedding_pending_since IS NULL AND c.embedded_text_hash=md5(c.chunk_text)
          AND c.model=(SELECT value FROM public.config WHERE key='embedding_model')
          AND vector_dims(c.embedding)::text=(SELECT value FROM public.config WHERE key='embedding_dimensions')
          AND p.embedding_signature=c.model || ':' || vector_dims(c.embedding)::text) IS TRUE))
    WHEN 'facts-backstop' THEN e.outcome->>'facts'='queued' AND EXISTS (
        SELECT FROM public.minion_jobs j WHERE j.name='facts-absorb'
          AND j.queue='default' AND j.status='waiting' AND to_jsonb(j.id)=e.outcome->'job_id'
          AND j.idempotency_key='facts-absorb:write:' || e.request_id::text
          AND j.data @> jsonb_build_object('sourceId',e.source_id,'slug',e.data->>'slug',
              'source','mcp:put_page','page_id',e.data->'page_id','revision',e.revision,
              'persistence_request_id',e.request_id,'visibility','private','remote_write',true))
    ELSE e.kind IN ('git','links') END
"""


# Assemble the fixed statements once. Only psql's quoted ids variable
# receives runtime data. Share the exact predicates across checks.
_EMBEDDING_CHECK_PARTS = (
    "SELECT EXISTS (SELECT FROM public.persistence_effects WHERE kind='embedding' AND (",
    OPEN_EFFECT,
    "))",
)
EMBEDDING_CHECK = "".join(_EMBEDDING_CHECK_PARTS)
_QUIET_CHECK_PARTS = (
    "SELECT",
    QUIET_OTHER,
    "AND NOT EXISTS (",
    "SELECT FROM public.persistence_effects WHERE",
    OPEN_EFFECT,
    ")",
)
QUIET_CHECK = "\n".join(_QUIET_CHECK_PARTS)
# Read one extra row to detect and reject a backlog over the 64-effect cap
# without aggregating the entire queue into the retry receipt.
_PENDING_EFFECTS_PARTS = (
    "WITH pending AS (SELECT * FROM public.persistence_effects WHERE",
    OPEN_EFFECT,
    "LIMIT 65) SELECT",
    EFFECT_KEYS,
    "FROM pending e",
    "HAVING bool_and((e.state IN ('queued','running') AND",
    MATCH_EFFECT,
    ") IS TRUE) AND",
    QUIET_OTHER,
)
PENDING_EFFECTS = "\n".join(_PENDING_EFFECTS_PARTS)
_COMMITTED_EFFECTS_PARTS = (
    "SELECT",
    EFFECT_KEYS,
    "FROM public.persistence_effects e",
    "WHERE e.state='committed' AND e.id IN",
    "(SELECT json_array_elements_text(:'ids'::json)::bigint) AND",
    MATCH_EFFECT,
    VERIFIED_OUTCOME,
)
COMMITTED_EFFECTS = "\n".join(_COMMITTED_EFFECTS_PARTS)


class UnfinishedWork(SetupError):
    """The database confirmed that native work remains outstanding."""


def require_quiet():
    # serve --http consumes post-commit effects even with the notifier
    # and sweeper disabled. Neither a committed request nor a complete
    # vector count proves that the old writer finished. Keep terminal
    # failures except for targets the native mirror can re-arm.
    quiet = sql(QUIET_CHECK)
    reason = (
        "Unfinished native work. Inspect writes, effects and source recovery "
        "with the matching previous image before upgrading. Do not clear the queues."
    )
    if quiet == "f":
        raise UnfinishedWork(reason)
    require(quiet == "t", reason)


def latest_schema(expected):
    probe = json.loads(cli("apply-migrations", "--list", "--json", "--require-db"))[
        "database"
    ]
    latest = probe["latest"]
    require(
        probe["status"] == "connected"
        and probe["schemaVer"] == expected
        and type(latest) is int
        and latest >= expected,
        SCHEMA_ERROR,
    )
    return latest


def sync_parent(path):
    directory = os.open(path.parent, os.O_DIRECTORY | os.O_RDONLY)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)


# Each destination needs independent replay from these exact starts. Do
# not infer transitive compatibility or authorize future native migrations.
REVIEWED_STARTS = {
    362: frozenset({358}),
    364: frozenset({294, 331, 343, 358, 362}),
}


def start_migration(marker, version, latest):
    # A crash after the version stamp still requires recovery. Never erase a
    # previous marker or infer that reaching the final version completed it.
    with marker.open("x", encoding="utf-8") as handle:
        os.fchmod(handle.fileno(), 0o600)
        json.dump({"from": version, "to": latest}, handle)
        handle.flush()
        os.fsync(handle.fileno())
    sync_parent(marker)


def migration_counts():
    # Only on a forward migration. EXISTS alone misses the loss of all but
    # one embedding. Full value and per-source comparisons belong in the lab.
    counts = json.loads(
        sql("""
        SELECT json_build_array(
          (SELECT count(*) FROM public.pages), count(*),
          count(*) FILTER (WHERE embedding IS NOT NULL))
        FROM public.content_chunks
    """)
    )
    require(
        isinstance(counts, list)
        and len(counts) == 3
        and all(type(n) is int and n >= 0 for n in counts)
        and counts[2] <= counts[1],
        "Could not verify page, chunk and vector counts.",
    )
    return counts


def validate():
    marker = ensure_no_migration()
    database()
    cfg = home() / "config.json"
    if not os.path.lexists(cfg):
        require(
            sql("SELECT count(*) FROM pg_tables WHERE schemaname='public'") == "0",
            "Existing database without config.json. Restore matching storage.",
        )
        return
    config = read(cfg)
    require(
        config.get("engine") == "postgres"
        and config.get("database_url") == os.environ["GBRAIN_DATABASE_URL"],
        ACCESS_ERROR,
    )
    version = current_schema()
    original = snapshot()
    check_embedding(config, original, os.environ)
    validate_sources(original["source_paths"])
    require(
        (not original["needs_mount"] or Path("/source/brain").is_dir())
        and (not original["needs_legacy"] or Path("/my-brain").is_dir()),
        "Expected source mount missing. Restore the saved template.",
    )
    same_runtime = runtime_matches(version)
    if not same_runtime:
        require_quiet()
    latest = latest_schema(version)
    if version < latest:
        if same_runtime:
            require_quiet()
        require(version in REVIEWED_STARTS.get(latest, ()), SCHEMA_ERROR)
        before = migration_counts()
        start_migration(marker, version, latest)
        print(
            f"Applying native GBrain schema migrations from {version} to {latest}.",
            flush=True,
        )
        result = json.loads(cli("init", "--migrate-only", "--json", timeout=7200))
        require(
            result.get("status") == "success"
            and result.get("engine") == "postgres"
            and result.get("mode") == "migrate-only"
            and current_schema() == latest
            and latest_schema(latest) == latest,
            "Incomplete migration. Keep clients stopped and verify the recovery copy.",
        )
        require(
            config == read(cfg) and snapshot() == original,
            "Native settings changed during migration.",
        )
        database()
        require_quiet()
        require(
            migration_counts() == before,
            "Page, chunk or vector counts changed. Verify the pre-upgrade recovery copy.",
        )
        require(
            read(marker) == {"from": version, "to": latest},
            "Unexpected migration marker. Preserve the failed copy for recovery.",
        )
        marker.unlink()
        sync_parent(marker)


if __name__ == "__main__":
    try:
        if sys.argv[1:] == ["--record"]:
            record_runtime()
        else:
            require(not sys.argv[1:], SCHEMA_ERROR)
            validate()
    except SetupError as error:
        sys.exit(str(error))
    except (OSError, ValueError, AttributeError, KeyError, RuntimeError, TypeError):
        sys.exit(
            "Existing configuration or database check failed. Verify the matching backup."
        )

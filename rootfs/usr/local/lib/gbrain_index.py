"""Run once after HTTP starts. Keep failed and deferred work resumable."""

import fcntl
import json
import os
import re
import sys

import gbrain_setup
from gbrain_settings import automatic_embedding
from gbrain_setup import (
    RUN,
    SetupError,
    cli,
    home,
    pending_import,
    read,
    require,
    save,
    sql,
)


def report(state, source, **values):
    save(home() / "aio-status.json", {"state": state, "source": source, **values})
    print(f"GBrain first index for {source}: {state}", flush=True)


def check_sync(receipt, source):
    watermark = receipt.get("watermark", {})
    pending = watermark.get("pending", {})
    drain = receipt.get("drain", {})
    require(
        receipt.get("source_id") == source
        and watermark.get("source_id") == source
        and pending.get("count") == 0
        and receipt.get("sync_status") in ("first_sync", "synced", "up_to_date")
        and receipt.get("outcome", "synced") == "synced"
        and drain.get("outcome", "synced") == "synced"
        and not any(
            (
                drain.get("remaining"),
                drain.get("waived"),
                pending.get("held_files"),
                pending.get("deletes_withheld"),
                pending.get("files_behind"),
                (pending.get("requests") or {}).get("count"),
                (pending.get("commits_behind") or {}).get("count"),
                receipt.get("failed_files"),
                receipt.get("failures"),
                receipt.get("held_count"),
                receipt.get("holds_outstanding"),
                receipt.get("dry_run"),
                receipt.get("embedded"),
                receipt.get("malformed_skipped"),
                receipt.get("failed"),
            )
        ),
        "First sync incomplete. Inspect the source and retry after resolving the hold.",
    )


def coverage(source, model, width):
    result = sql(
        """
        SELECT count(c.id), count(*) FILTER (WHERE c.id IS NOT NULL AND c.embedding IS NULL),
               min(vector_dims(c.embedding)), max(vector_dims(c.embedding)),
               count(*) FILTER (WHERE c.id IS NULL AND coalesce(p.compiled_truth, '') <> ''),
               count(*) FILTER (WHERE c.embedding IS NOT NULL AND
                  (p.embedding_signature IS DISTINCT FROM :'signature'
                   OR c.model IS DISTINCT FROM :'model'
                   OR vector_dims(c.embedding) <> :'dims'::int))
        FROM pages p LEFT JOIN content_chunks c ON c.page_id=p.id
            AND c.retired_generation IS NULL AND c.modality='text'
        WHERE p.source_id=:'source' AND p.deleted_at IS NULL
            AND NOT (COALESCE(p.frontmatter, '{}'::jsonb) ? 'embed_skip')
    """,
        source=source,
        model=model,
        signature=f"{model}:{width}",
        dims=width,
    )
    chunks, missing, low, high, unchunked, uncertain = (
        int(x or 0) for x in result.split("|")
    )
    require(
        not uncertain,
        "Unverified existing vectors. Review embedding migration before indexing.",
    )
    return {
        "chunks": chunks,
        "missing": missing,
        "min_width": low,
        "max_width": high,
        "unchunked": unchunked,
    }


def verify_embedding(state, config):
    """A provider probe can establish width, never vector-space identity."""
    reason = "Embedding identity changed or uncertain. Review gbrain migrate embeddings --status --json."
    require("embedding" in state, reason)
    plane = state["embedding"]
    if plane is None:
        require(config.get("embedding_disabled") is True, reason)
        return
    model, width = plane["model"], plane["dims"]
    require(
        not config.get("embedding_disabled")
        and config.get("embedding_model") == model
        and config.get("embedding_dimensions") == width
        and isinstance(model, str)
        and isinstance(width, int)
        and width > 0,
        reason,
    )
    status = json.loads(cli("migrate", "embeddings", "--status", "--json"))
    require(
        status.get("status") == "status"
        and status["identity"]["engine"] == "postgres"
        and status["marker"]["kind"] == "none"
        and status["file_plane"] == plane
        and status["db_plane"] == {"model": model, "dims": str(width)}
        and status["column_dims"] == width
        and status["env"]["model"] in (None, model)
        and status["env"]["dims"] in (None, str(width))
        and status["stale_vs_target"]["false_stamped"] == 0
        and all(
            row["signature"] in (None, f"{model}:{width}")
            for row in status["signature_census"]
        ),
        reason,
    )


def ollama_endpoint(config):
    """Native embedding merges file > DB > environment. The probe omits DB."""
    saved = config.get("provider_base_urls") or {}
    if "ollama" in saved:
        return saved["ollama"]
    return sql(
        "SELECT value FROM config WHERE key='provider_base_urls.ollama'"
    ) or os.environ.get("OLLAMA_BASE_URL")


def text_only(config):
    # Check the native file as well as the environment. An enabled image
    # provider can point somewhere other than the local text endpoint.
    return not (config.get("embedding_multimodal") or config.get("embedding_image_ocr"))


def index(source):
    gbrain_setup.check_source_id(source)
    first_exam = home() / "need-first-doctor"
    if os.path.lexists(first_exam):
        require(
            gbrain_setup.empty_marker(first_exam)
            and not os.path.lexists(home() / "first-doctor.done"),
            "Unexpected first diagnostic marker. Review the existing receipt.",
        )
    marker = home() / "need-first-sync"
    journal = home() / "aio-setup.json"
    if not os.path.lexists(journal):
        require(not pending_import(), "Legacy import paused. Review pending work.")
        report("existing_configuration", source)
        return
    state = read(journal)
    require(
        state.get("version") == 1
        and state.get("phase") == "configured"
        and state.get("plain_import_pending") is False,
        "First import is awaiting approval or incomplete. Check the setup journal.",
    )
    graph = home() / "need-graph-backfill"
    if os.path.lexists(graph):
        require(
            gbrain_setup.empty_marker(graph)
            and not os.path.lexists(home() / "graph-backfill.done")
            and state.get("empty_root") is not True
            and state.get("source") == source
            and state.get("sync") in ("pending", "confirmed", "complete"),
            "Unexpected graph backfill marker. Review pending work.",
        )
    if not os.path.lexists(marker):
        require(state.get("sync") in (None, "complete"), "Missing first sync marker.")
        status = home() / "aio-status.json"
        # Native registration may change the selected writer after an
        # internal-only install. A finished first index is never a reason
        # to replay it or retain a stale receipt for a different source.
        summary = read(status) if os.path.lexists(status) else {}
        if (
            summary.get("source") != source
            or summary.get("state") in ("recovery_required", "legacy_import_pending")
            or (
                summary.get("state") == "internal_configuration"
                and gbrain_setup.MOUNT.is_dir()
            )
        ):
            report("existing_configuration", source)
        return
    require(
        gbrain_setup.empty_marker(marker)
        and state.get("source") == source
        and (
            state.get("sync") in ("pending", "confirmed")
            or (
                state.get("sync") == "not_required"
                and state.get("empty_root") is True
                and state.get("import_kind") == "new"
                and source == "default"
            )
        ),
        "First sync changed or was interrupted. Review the original source and receipt.",
    )
    gbrain_setup.verify_import(state, gbrain_setup.MOUNT)
    config = read(home() / "config.json")
    verify_embedding(state, config)
    if state["sync"] == "pending":
        report("syncing", source)
        args = [
            "sync",
            "--source",
            source,
            "--no-pull",
            "--no-extract",
            "--json",
            "--no-embed",
        ]
        # A crash on either side of native sync leaves an uncertain result.
        # Do not replay it. A deferred provider alone needs no second import.
        save(journal, {**state, "sync": "running"})
        check_sync(json.loads(cli(*args, timeout=3600)), source)
        save(journal, {**state, "sync": "confirmed"})
    if config.get("embedding_disabled"):
        report("keyword_only", source)
    else:
        model, width = config["embedding_model"], config["embedding_dimensions"]
        local = model.startswith("ollama:")
        endpoint = ollama_endpoint(config) if local else None
        if local and not endpoint:
            report("waiting_for_ollama", source)
            return
        if not text_only(config) or not automatic_embedding(
            model, endpoint, os.environ
        ):
            report("manual_embeddings", source)
            save(journal, {**state, "sync": "complete"})
            marker.unlink()
            return
        stats = coverage(source, model, width)
        report("checking_provider", source)
        probe = cli(
            "providers",
            "test",
            "--touchpoint",
            "embedding",
            env=dict(os.environ, OLLAMA_BASE_URL=endpoint),
            timeout=90,
        )
        require(
            re.search(rf"\b{int(width)} dims\b", probe),
            "Provider returned a different vector width. Keep the existing embedding identity.",
        )
        if stats["missing"] or stats["unchunked"]:
            # Both the sync and the probe can take minutes. Re-read the
            # effective routing and identity before sending any document text.
            current = read(home() / "config.json")
            verify_embedding(state, current)
            require(
                ollama_endpoint(current) == endpoint
                and text_only(current)
                and automatic_embedding(model, endpoint, os.environ),
                "Provider changed during first index. Check the selected endpoint.",
            )
            report("embedding", source, **stats)
            cli(
                "embed",
                "--stale",
                "--no-images",
                "--source",
                source,
                "--catch-up",
                timeout=3600,
            )
            stats = coverage(source, model, width)
        if stats["chunks"] or stats["unchunked"]:
            require(
                not stats["missing"]
                and not stats["unchunked"]
                and stats["min_width"] == stats["max_width"] == width,
                "Index coverage incomplete. Check gbrain embed and retry.",
            )
            report("indexed", source, **stats)
        else:
            report("empty", source)
    save(journal, {**state, "sync": "complete"})
    marker.unlink()


def main():
    with (RUN / "index.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        source = (RUN / "ready").read_text().strip()
        try:
            index(source)
        except (OSError, SetupError, TypeError, KeyError, ValueError):
            report("index_incomplete", source)
            raise


if __name__ == "__main__":
    try:
        main()
    except SetupError as exc:
        print(f"GBrain index pending. {exc}", file=sys.stderr)
        sys.exit(1)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        print(
            f"GBrain index pending. Invalid state ({type(exc).__name__}).",
            file=sys.stderr,
        )
        sys.exit(1)

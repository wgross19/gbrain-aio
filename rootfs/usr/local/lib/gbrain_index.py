"""Run once after HTTP starts. Keep failed and deferred work resumable."""

import fcntl
import json
import os
import re
import sys

from gbrain_setup import RUN, SetupError, cli, home, read, require, save, sql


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
                pending.get("count"),
                receipt.get("malformed_skipped"),
                receipt.get("failed"),
            )
        ),
        "First sync incomplete. Inspect the source and retry after resolving the hold.",
    )


def coverage(source):
    result = sql(
        """
        SELECT count(c.id), count(*) FILTER (WHERE c.id IS NOT NULL AND c.embedding IS NULL),
               min(vector_dims(c.embedding)), max(vector_dims(c.embedding)),
               count(*) FILTER (WHERE c.id IS NULL AND coalesce(p.compiled_truth, '') <> '')
        FROM pages p LEFT JOIN content_chunks c ON c.page_id=p.id
            AND c.retired_generation IS NULL AND c.modality='text'
        WHERE p.source_id=:'source' AND p.deleted_at IS NULL
    """,
        source=source,
    )
    chunks, missing, low, high, unchunked = (int(x or 0) for x in result.split("|"))
    return {
        "chunks": chunks,
        "missing": missing,
        "min_width": low,
        "max_width": high,
        "unchunked": unchunked,
    }


def previous_sync(source):
    """Honor a pending job from an older wrapper. Never infer success from its ID."""
    if not (home() / "need-graph-backfill").exists():
        return
    job = home() / "first-sync.job"
    require(
        job.is_file(),
        "Missing legacy sync receipt. Inspect first sync before graph extraction.",
    )
    job_id = job.read_text().strip()
    require(re.fullmatch(r"[a-zA-Z0-9_-]+", job_id), "Invalid legacy job ID.")
    receipt = json.loads(cli("jobs", "get", job_id, "--json"))
    require(
        receipt.get("status") == "completed"
        and receipt.get("params", {}).get("sourceId") == source,
        "Legacy sync not confirmed. Inspect the original job.",
    )


def index(source):
    marker = home() / "need-first-sync"
    journal = home() / "aio-setup.json"
    legacy = not journal.exists()
    if not marker.is_file():
        if legacy:
            previous_sync(source)
            report("existing_configuration", source)
        else:
            status = home() / "aio-status.json"
            if status.exists() and read(status)["state"] == "recovery_required":
                report("existing_configuration", source)
        return
    if not legacy:
        require(
            (state := read(journal))["source"] == source
            and not state.get("plain_import_pending"),
            "Source changed before first sync. Review the selected source.",
        )
    config = read(home() / "config.json")
    report("syncing", source)
    args = ["sync", "--source", source, "--no-pull", "--no-extract", "--json"]
    if not legacy:
        args.append("--no-embed")
    check_sync(json.loads(cli(*args, timeout=3600)), source)
    if legacy:
        report("legacy_sync_complete", source)
    elif config.get("embedding_disabled"):
        report("keyword_only", source)
    else:
        model, width = config["embedding_model"], config["embedding_dimensions"]
        if model.startswith("ollama:") and not (
            os.environ.get("OLLAMA_BASE_URL")
            or config.get("provider_base_urls", {}).get("ollama")
        ):
            report("waiting_for_ollama", source)
            return
        report("checking_provider", source)
        probe = cli("providers", "test", "--touchpoint", "embedding", timeout=90)
        require(
            re.search(rf"\b{int(width)} dims\b", probe),
            "Provider returned a different vector width. Keep the existing embedding identity.",
        )
        stats = coverage(source)
        if stats["missing"] or stats["unchunked"]:
            report("embedding", source, **stats)
            cli(
                "embed",
                "--stale",
                "--source",
                source,
                "--catch-up",
                "--include-null-signature",
                timeout=3600,
            )
            stats = coverage(source)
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

"""Evidence dispositions: closed reasons, no inferred loss, Preview never irrecoverable."""

from __future__ import annotations

from cks_picks_cfb.season.history.adapters.catalog import (
    DISPOSITIONS,
    REASONS,
    release_dispositions,
)


def _release(rid: str, **extra: str | None) -> dict[str, str | None]:
    return {
        "release_id": rid,
        "environment": rid.partition("-")[0],
        "status": "active",
        **extra,
    }


def _pointer(run: str) -> dict[str, str | None]:
    return {"run_id": run, "environment": "production"}


def _by_identity(
    rows: list[dict[str, str | None]],
) -> dict[str, tuple[str | None, str | None]]:
    return {r["identity"] or "": (r["disposition"], r["reason"]) for r in rows}


def test_pointer_run_preserved_in_legacy_archive_is_not_irrecoverable() -> None:
    rows = release_dispositions(
        [], [_pointer("legacy-run"), _pointer("lost-run")],
        bundled=[], preserved_run_ids=["legacy-run"],
    )  # fmt: skip

    got = _by_identity(rows)
    assert got["legacy-run"] == (
        "metadata_only",
        "pointer_run_preserved_in_legacy_archive",
    )
    # absence of a catalog row, bundle and preserved run is not proof of loss
    assert got["lost-run"] == ("not_verified", "pointer_without_catalog_bundle_or_run")
    assert all(d != "irrecoverable" for d, _ in got.values())


def test_bundle_without_catalog_row_is_bundled_with_its_reason() -> None:
    rows = release_dispositions(
        [_release("production-season-2026-a")],
        [],
        bundled=["season-2026-a", "season-2026-orphan"],
    )

    got = _by_identity(rows)
    assert got["production-season-2026-a"] == ("bundled", None)
    assert got["season-2026-orphan"] == ("bundled", "catalog_row_missing_for_bundle")


def test_preview_is_never_irrecoverable_even_when_marked_pruned() -> None:
    rows = release_dispositions(
        [_release("preview-season-2026-p", status="pruned")], [], bundled=[],
        pruned_release_ids=["preview-season-2026-p"],
    )  # fmt: skip

    assert _by_identity(rows) == {
        "preview-season-2026-p": ("not_verified", "preview_not_inspected")
    }


def test_irrecoverable_needs_positive_pruned_evidence_and_no_export() -> None:
    releases = [
        _release("production-season-2026-pruned", status="pruned"),
        _release("production-season-2026-exported", status="pruned"),
        _release("production-season-2026-silent"),
    ]

    rows = release_dispositions(
        releases,
        [],
        bundled=[],
        exported_release_ids=["production-season-2026-exported"],
    )

    assert _by_identity(rows) == {
        "production-season-2026-pruned": ("irrecoverable", "release_pruned_no_export"),
        "production-season-2026-exported": ("metadata_only", None),
        "production-season-2026-silent": (
            "not_verified",
            "publication_evidence_absent",
        ),
    }


def test_export_manifest_pruned_release_missing_from_catalog_is_classified() -> None:
    rows = release_dispositions(
        [], [], bundled=[],
        pruned_release_ids=["production-season-2026-x", "production-season-2026-y"],
        exported_release_ids=["production-season-2026-y"],
    )  # fmt: skip

    assert _by_identity(rows) == {
        "production-season-2026-x": ("irrecoverable", "release_pruned_no_export"),
        "production-season-2026-y": ("metadata_only", None),
    }


def test_every_disposition_and_reason_is_from_the_closed_sets() -> None:
    rows = release_dispositions(
        [
            _release("production-season-2026-a"),
            _release("preview-season-2026-b"),
            _release("production-season-2026-c", status="pruned"),
        ],
        [_pointer("season-2026-a"), _pointer("legacy"), _pointer("gone")],
        bundled=["bundle-only"],
        preserved_run_ids=["legacy"],
    )

    assert {r["disposition"] for r in rows} <= DISPOSITIONS
    assert {r["reason"] for r in rows if r["reason"]} <= REASONS
    assert "preview_not_inspected" in REASONS and "not_verified" in DISPOSITIONS

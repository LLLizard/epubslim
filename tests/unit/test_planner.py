"""Pure offline unit tests for epubslim.core.planner (zero disk I/O)."""

from __future__ import annotations

import pytest

from epubslim.core.contracts import (
    BatchAction,
    ConflictPolicy,
    ContractValidationError,
    MetadataOptions,
    ProcessingOptions,
)
from epubslim.core.planner import (
    deduplicate_filename,
    has_conflicts,
    normalize_plan_path,
    plan_batch,
    validate_processing_options,
)

pytestmark = pytest.mark.unit


def test_plan_batch_policies_fail_skip_overwrite_rename() -> None:
    items = [
        ("in/a.epub", "out/Book.epub"),
        ("in/b.epub", "out/book.epub"),  # intra-batch case-insensitive collision
        ("in/c.epub", "out/Existing.epub"),  # collides with existing file on disk
    ]
    existing = ["out/existing.epub"]

    fail_plan = plan_batch(items, existing_outputs=existing, policy=ConflictPolicy.FAIL)
    assert has_conflicts(fail_plan) is True
    assert [e.action for e in fail_plan.entries] == [
        BatchAction.PROCESS,
        BatchAction.CONFLICT,
        BatchAction.CONFLICT,
    ]

    skip_plan = plan_batch(items, existing_outputs=existing, policy=ConflictPolicy.SKIP)
    assert has_conflicts(skip_plan) is False
    assert [e.action for e in skip_plan.entries] == [
        BatchAction.PROCESS,
        BatchAction.SKIP,
        BatchAction.SKIP,
    ]

    overwrite_plan = plan_batch(items, existing_outputs=existing, policy=ConflictPolicy.OVERWRITE)
    # Existing disk file is overwritten, but intra-batch sibling collision remains CONFLICT.
    assert has_conflicts(overwrite_plan) is True
    assert [e.action for e in overwrite_plan.entries] == [
        BatchAction.PROCESS,
        BatchAction.CONFLICT,
        BatchAction.OVERWRITE,
    ]

    rename_plan = plan_batch(items, existing_outputs=existing, policy=ConflictPolicy.RENAME)
    assert has_conflicts(rename_plan) is False
    assert [e.action for e in rename_plan.entries] == [
        BatchAction.PROCESS,
        BatchAction.RENAME,
        BatchAction.RENAME,
    ]
    assert rename_plan.entries[1].planned_output_path == "out/book (2).epub"
    assert rename_plan.entries[2].planned_output_path == "out/Existing (2).epub"


def test_plan_batch_never_overwrites_source_in_place() -> None:
    items = [
        ("books/novel.epub", "books/novel.epub"),
        ("books/other.epub", "books/novel.epub"),
    ]

    for policy in (ConflictPolicy.FAIL, ConflictPolicy.OVERWRITE):
        plan = plan_batch(items, policy=policy)
        assert has_conflicts(plan) is True
        assert all(entry.action is BatchAction.CONFLICT for entry in plan.entries)

    skip_plan = plan_batch(items, policy=ConflictPolicy.SKIP)
    assert has_conflicts(skip_plan) is False
    assert [e.action for e in skip_plan.entries] == [BatchAction.SKIP, BatchAction.SKIP]

    rename_plan = plan_batch(items, policy=ConflictPolicy.RENAME)
    assert has_conflicts(rename_plan) is False
    assert [e.planned_output_path for e in rename_plan.entries] == [
        "books/novel (2).epub",
        "books/novel (3).epub",
    ]


def test_deduplicate_filename_preserves_kepub_and_epub_extensions() -> None:
    taken = {
        normalize_plan_path("out/story.epub"),
        normalize_plan_path("out/story (2).epub"),
        normalize_plan_path("out/manga.kepub.epub"),
    }
    assert deduplicate_filename("out/story.epub", taken) == "out/story (3).epub"
    assert deduplicate_filename("out/manga.kepub.epub", taken) == "out/manga (2).kepub.epub"


def test_validate_processing_options_rejects_bad_template() -> None:
    validate_processing_options(ProcessingOptions())

    bad_opts = ProcessingOptions(
        metadata=MetadataOptions(
            filename_format="custom",
            filename_template="{series} - {not_allowed}",
        )
    )
    with pytest.raises(ContractValidationError):
        validate_processing_options(bad_opts)

"""Pure pre-flight option validation and deterministic batch conflict planning.

Strictly pure domain logic: zero disk I/O, network, subprocess, or OS path imports.
"""

from __future__ import annotations

import posixpath
from collections.abc import Collection, Sequence

from epubslim.core.contracts import (
    BatchAction,
    BatchPlan,
    BatchPlanEntry,
    ConflictPolicy,
    ProcessingOptions,
)
from epubslim.core.metadata import validate_filename_template


def validate_processing_options(options: ProcessingOptions) -> None:
    """Validate cross-field processing option invariants prior to pipeline execution."""
    validate_filename_template(
        options.metadata.filename_format,
        options.metadata.filename_template,
    )


def normalize_plan_path(path_str: str, *, case_insensitive: bool = True) -> str:
    """Normalize a path string for deterministic cross-platform collision comparison."""
    unified = path_str.replace("\\", "/")
    normalized = posixpath.normpath(unified) if unified else ""
    return normalized.casefold() if case_insensitive else normalized


def _split_dir_and_name(path_str: str) -> tuple[str, str, str]:
    """Split path into (dir_prefix, sep, filename) preserving original separator."""
    last_fwd = path_str.rfind("/")
    last_back = path_str.rfind("\\")
    idx = max(last_fwd, last_back)
    if idx < 0:
        return "", "", path_str
    return path_str[:idx], path_str[idx], path_str[idx + 1 :]


def _split_epub_stem_and_ext(filename: str) -> tuple[str, str]:
    lower = filename.lower()
    if lower.endswith(".kepub.epub"):
        return filename[:-11], filename[-11:]
    if lower.endswith(".epub"):
        return filename[:-5], filename[-5:]
    dot_idx = filename.rfind(".")
    if dot_idx > 0:
        return filename[:dot_idx], filename[dot_idx:]
    return filename, ""


def deduplicate_filename(
    path_str: str,
    taken: set[str],
    *,
    case_insensitive: bool = True,
) -> str:
    """Return a deterministic non-colliding path by appending ' (2)', ' (3)', ... before ext."""
    key = normalize_plan_path(path_str, case_insensitive=case_insensitive)
    if key not in taken:
        return path_str

    dir_prefix, sep, filename = _split_dir_and_name(path_str)
    stem, ext = _split_epub_stem_and_ext(filename)

    counter = 2
    while True:
        new_name = f"{stem} ({counter}){ext}"
        candidate = f"{dir_prefix}{sep}{new_name}" if sep else new_name
        cand_key = normalize_plan_path(candidate, case_insensitive=case_insensitive)
        if cand_key not in taken:
            return candidate
        counter += 1


def plan_batch(
    items: Sequence[tuple[str, str]],
    *,
    existing_outputs: Collection[str] = (),
    policy: ConflictPolicy = ConflictPolicy.FAIL,
    case_insensitive: bool = True,
) -> BatchPlan:
    """Build a deterministic pre-flight BatchPlan resolving existing and intra-batch collisions.

    Invariants:
    - Never schedules an output path that overwrites any input source path in place.
    - Never silently overwrites an earlier item from the same batch.
    """
    source_keys: set[str] = {
        normalize_plan_path(inp, case_insensitive=case_insensitive) for inp, _ in items
    }
    existing_keys: set[str] = {
        normalize_plan_path(out, case_insensitive=case_insensitive) for out in existing_outputs
    }
    claimed_keys: set[str] = set()
    entries: list[BatchPlanEntry] = []

    for input_path, candidate_output in items:
        cand_key = normalize_plan_path(candidate_output, case_insensitive=case_insensitive)
        hits_source = cand_key in source_keys
        hits_claimed = cand_key in claimed_keys
        hits_existing = cand_key in existing_keys

        if hits_source or hits_claimed:
            if policy is ConflictPolicy.RENAME:
                taken = source_keys | existing_keys | claimed_keys
                renamed = deduplicate_filename(
                    candidate_output,
                    taken,
                    case_insensitive=case_insensitive,
                )
                claimed_keys.add(normalize_plan_path(renamed, case_insensitive=case_insensitive))
                entries.append(
                    BatchPlanEntry(
                        input_path=input_path,
                        planned_output_path=renamed,
                        action=BatchAction.RENAME,
                    )
                )
            elif policy is ConflictPolicy.SKIP:
                entries.append(
                    BatchPlanEntry(
                        input_path=input_path,
                        planned_output_path=candidate_output,
                        action=BatchAction.SKIP,
                    )
                )
            else:
                # Both FAIL and OVERWRITE refuse to overwrite source files or intra-batch siblings.
                entries.append(
                    BatchPlanEntry(
                        input_path=input_path,
                        planned_output_path=candidate_output,
                        action=BatchAction.CONFLICT,
                    )
                )
            continue

        if hits_existing:
            if policy is ConflictPolicy.FAIL:
                entries.append(
                    BatchPlanEntry(
                        input_path=input_path,
                        planned_output_path=candidate_output,
                        action=BatchAction.CONFLICT,
                    )
                )
            elif policy is ConflictPolicy.SKIP:
                entries.append(
                    BatchPlanEntry(
                        input_path=input_path,
                        planned_output_path=candidate_output,
                        action=BatchAction.SKIP,
                    )
                )
            elif policy is ConflictPolicy.OVERWRITE:
                claimed_keys.add(cand_key)
                entries.append(
                    BatchPlanEntry(
                        input_path=input_path,
                        planned_output_path=candidate_output,
                        action=BatchAction.OVERWRITE,
                    )
                )
            else:
                taken = source_keys | existing_keys | claimed_keys
                renamed = deduplicate_filename(
                    candidate_output,
                    taken,
                    case_insensitive=case_insensitive,
                )
                claimed_keys.add(normalize_plan_path(renamed, case_insensitive=case_insensitive))
                entries.append(
                    BatchPlanEntry(
                        input_path=input_path,
                        planned_output_path=renamed,
                        action=BatchAction.RENAME,
                    )
                )
            continue

        claimed_keys.add(cand_key)
        entries.append(
            BatchPlanEntry(
                input_path=input_path,
                planned_output_path=candidate_output,
                action=BatchAction.PROCESS,
            )
        )

    return BatchPlan(policy=policy, entries=entries)


def has_conflicts(plan: BatchPlan) -> bool:
    """Return True if any entry in the plan is unresolved (BatchAction.CONFLICT)."""
    return any(entry.action is BatchAction.CONFLICT for entry in plan.entries)


__all__ = [
    "deduplicate_filename",
    "has_conflicts",
    "normalize_plan_path",
    "plan_batch",
    "validate_processing_options",
]

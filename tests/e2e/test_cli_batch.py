"""Consolidated end-to-end tests for engine/batch.py and the local CLI."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest
from tests.testkit import (
    assert_opf_manifest_and_spine_valid,
    assert_toc_targets_resolve,
    assert_valid_epub_zip,
    assert_valid_xhtml_documents,
    build_drm_epub,
    build_kepub_epub,
    build_minimal_epub2,
    build_minimal_epub3,
)

from epubslim.cli.__main__ import main as cli_main
from epubslim.core.contracts import (
    BatchAction,
    BatchSummary,
    ErrorCode,
    InspectionResult,
    OptimizationReport,
    ProgressEvent,
)
from epubslim.engine import pipeline as pipeline_mod

pytestmark = pytest.mark.e2e

REPO_ROOT = Path(__file__).resolve().parent.parent.parent


def _run_cli(*args: str, cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
    env = dict(os.environ)
    env["PYTHONUTF8"] = "1"
    return subprocess.run(
        [sys.executable, "-m", "epubslim", *args],
        cwd=cwd or REPO_ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
        check=False,
    )


def test_cli_profiles_and_inspect_human_and_json(tmp_path: Path) -> None:
    # 1. profiles --json and human output.
    prof_json = _run_cli("profiles", "--json")
    assert prof_json.returncode == 0, prof_json.stderr
    prof_data = json.loads(prof_json.stdout)
    assert prof_data["default_device"] == "x4_classic"
    assert prof_data["default_preset"] == "balanced"
    assert "firmwares" not in prof_data
    assert "default_firmware" not in prof_data
    assert len(prof_data["devices"]) == 3
    assert len(prof_data["presets"]) == 5

    prof_human = _run_cli("profiles")
    assert prof_human.returncode == 0
    assert "x4_classic" in prof_human.stdout
    assert "balanced" in prof_human.stdout
    assert "text_only" in prof_human.stdout
    assert "Firmwares:" not in prof_human.stdout

    # 2. inspect single valid .kepub.epub.
    kepub_src = tmp_path / "story.kepub.epub"
    kepub_src.write_bytes(build_kepub_epub())

    insp_json = _run_cli("inspect", str(kepub_src), "--json")
    assert insp_json.returncode == 0, insp_json.stderr
    parsed_insp = InspectionResult.from_dict(json.loads(insp_json.stdout))
    assert parsed_insp.error_code is ErrorCode.OK
    assert parsed_insp.is_kepub is True
    assert parsed_insp.has_drm is False
    assert parsed_insp.metadata.title == "Kobo Edition Book"
    assert parsed_insp.diagnostics.chapter_count >= 1

    insp_human = _run_cli("inspect", str(kepub_src))
    assert insp_human.returncode == 0
    assert "Kobo Edition Book" in insp_human.stdout
    assert "kepub" in insp_human.stdout

    # 3. inspect DRM file -> exit code 3.
    drm_src = tmp_path / "locked.epub"
    drm_src.write_bytes(build_drm_epub("rights"))

    insp_drm = _run_cli("inspect", str(drm_src), "--json")
    assert insp_drm.returncode == 3
    drm_payload = InspectionResult.from_dict(json.loads(insp_drm.stdout))
    assert drm_payload.has_drm is True
    assert drm_payload.error_code is ErrorCode.DRM_PROTECTED

    # 4. inspect mixed valid + DRM -> exit code 1 with structured multi-result JSON.
    insp_mixed = _run_cli("inspect", str(kepub_src), str(drm_src), "--json")
    assert insp_mixed.returncode == 1
    mixed_data = json.loads(insp_mixed.stdout)
    assert mixed_data["total"] == 2
    assert len(mixed_data["results"]) == 2
    assert mixed_data["results"][0]["error_code"] == "OK"
    assert mixed_data["results"][1]["error_code"] == "DRM_PROTECTED"


def test_cli_optimize_single_file_output_routing_and_json(tmp_path: Path) -> None:
    src = tmp_path / "book.epub"
    raw_bytes = build_minimal_epub2()
    src.write_bytes(raw_bytes)

    # 1. Default routing -> <input_parent>/optimized/<formatted_name>.epub.
    res_default = _run_cli("optimize", str(src), "--json")
    assert res_default.returncode == 0, res_default.stderr
    report = OptimizationReport.from_dict(json.loads(res_default.stdout))
    assert report.success is True
    assert report.error_code is ErrorCode.OK
    assert report.output_filename == "Isaac Asimov - Minimal EPUB 2.epub"
    assert "[100%]" in res_default.stderr

    expected_default_out = tmp_path / "optimized" / report.output_filename
    assert expected_default_out.is_file()
    out_bytes = expected_default_out.read_bytes()
    assert_valid_epub_zip(out_bytes, require_stored_media=True)
    assert_opf_manifest_and_spine_valid(out_bytes)
    assert_valid_xhtml_documents(out_bytes)
    assert_toc_targets_resolve(out_bytes)
    assert src.read_bytes() == raw_bytes

    # 2. Direct --output routing with custom template.
    direct_out = tmp_path / "custom_out" / "single.epub"
    res_direct = _run_cli(
        "optimize",
        str(src),
        "--output",
        str(direct_out),
        "--preset",
        "text_only",
        "--filename-template",
        "{series} #{series_index} - {title}",
        "--json",
    )
    assert res_direct.returncode == 0, res_direct.stderr
    direct_report = OptimizationReport.from_dict(json.loads(res_direct.stdout))
    assert direct_report.success is True
    assert direct_report.output_filename == "Fondazione #1 - Minimal EPUB 2.epub"
    assert direct_out.is_file()
    assert_valid_epub_zip(direct_out.read_bytes(), require_stored_media=True)

    # 3. In-place --output pointing to source itself must fail with exit code 2.
    res_inplace = _run_cli(
        "optimize",
        str(src),
        "--output",
        str(src),
        "--on-conflict",
        "overwrite",
        "--json",
    )
    assert res_inplace.returncode == 2
    inplace_report = OptimizationReport.from_dict(json.loads(res_inplace.stdout))
    assert inplace_report.success is False
    assert inplace_report.error_code is ErrorCode.OUTPUT_COLLISION
    assert src.read_bytes() == raw_bytes

    # 4. Invalid option range -> exit code 2.
    res_bad_opt = _run_cli("optimize", str(src), "--jpeg-quality", "10", "--json")
    assert res_bad_opt.returncode == 2
    assert json.loads(res_bad_opt.stdout)["error_code"] == "INVALID_OPTIONS"


def test_cli_batch_recursive_preserve_tree_and_conflict_policies(tmp_path: Path) -> None:
    lib_dir = tmp_path / "library"
    sub_a = lib_dir / "scifi"
    sub_b = lib_dir / "kobo" / "nested"
    sub_a.mkdir(parents=True)
    sub_b.mkdir(parents=True)

    ep2 = sub_a / "asimov.epub"
    ep3 = sub_a / "epub3.epub"
    kepub = sub_b / "story.kepub.epub"
    (sub_b / "readme.txt").write_text("ignore me during dir scan", encoding="utf-8")

    ep2.write_bytes(build_minimal_epub2())
    ep3.write_bytes(build_minimal_epub3())
    kepub.write_bytes(build_kepub_epub())

    out_dir = tmp_path / "out_tree"

    # Passing a directory without --recursive must fail with exit code 2.
    res_no_rec = _run_cli("optimize", str(lib_dir), "--output-dir", str(out_dir))
    assert res_no_rec.returncode == 2
    assert not out_dir.exists()

    # Initial recursive run with --preserve-tree succeeds and preserves nested dirs.
    res_first = _run_cli(
        "optimize",
        str(lib_dir),
        "--recursive",
        "--output-dir",
        str(out_dir),
        "--preserve-tree",
        "--json",
    )
    assert res_first.returncode == 0, res_first.stderr
    summary_first = BatchSummary.from_dict(json.loads(res_first.stdout))
    assert summary_first.total == 3
    assert summary_first.succeeded == 3
    assert summary_first.failed == 0
    assert summary_first.skipped == 0

    expected_a = out_dir / "scifi" / "Isaac Asimov - Minimal EPUB 2.epub"
    expected_b = out_dir / "kobo" / "nested" / "Kobo Author - Kobo Edition Book.epub"
    assert expected_a.is_file()
    assert expected_b.is_file()
    assert_valid_epub_zip(expected_a.read_bytes(), require_stored_media=True)
    assert_valid_epub_zip(expected_b.read_bytes(), require_stored_media=True)

    # Policy: fail (default) -> exit code 2 and leaves existing files untouched.
    sentinel = b"SENTINEL-EXISTING-CONTENT"
    expected_a.write_bytes(sentinel)
    res_fail = _run_cli(
        "optimize",
        str(lib_dir),
        "--recursive",
        "--output-dir",
        str(out_dir),
        "--preserve-tree",
        "--on-conflict",
        "fail",
        "--json",
    )
    assert res_fail.returncode == 2
    summary_fail = BatchSummary.from_dict(json.loads(res_fail.stdout))
    assert summary_fail.failed == 3
    assert expected_a.read_bytes() == sentinel

    # Policy: skip -> exit code 0, skips existing files without overwriting sentinel.
    res_skip = _run_cli(
        "optimize",
        str(lib_dir),
        "--recursive",
        "--output-dir",
        str(out_dir),
        "--preserve-tree",
        "--on-conflict",
        "skip",
        "--json",
    )
    assert res_skip.returncode == 0, res_skip.stderr
    summary_skip = BatchSummary.from_dict(json.loads(res_skip.stdout))
    assert summary_skip.skipped == 3
    assert summary_skip.succeeded == 0
    assert all(item.action is BatchAction.SKIP for item in summary_skip.results)
    assert expected_a.read_bytes() == sentinel

    # Policy: rename -> creates deterministic " (2).epub" and skips already-existing "(2)" to "(3)".
    res_rename1 = _run_cli(
        "optimize",
        str(ep2),
        "--output-dir",
        str(out_dir / "scifi"),
        "--on-conflict",
        "rename",
        "--json",
    )
    assert res_rename1.returncode == 0, res_rename1.stderr
    renamed_2 = out_dir / "scifi" / "Isaac Asimov - Minimal EPUB 2 (2).epub"
    assert renamed_2.is_file()
    assert expected_a.read_bytes() == sentinel

    res_rename2 = _run_cli(
        "optimize",
        str(ep2),
        "--output-dir",
        str(out_dir / "scifi"),
        "--on-conflict",
        "rename",
        "--json",
    )
    assert res_rename2.returncode == 0, res_rename2.stderr
    renamed_3 = out_dir / "scifi" / "Isaac Asimov - Minimal EPUB 2 (3).epub"
    assert renamed_3.is_file()

    # Policy: overwrite -> replaces sentinel with valid optimized EPUB.
    res_overwrite = _run_cli(
        "optimize",
        str(ep2),
        "--output-dir",
        str(out_dir / "scifi"),
        "--on-conflict",
        "overwrite",
        "--json",
    )
    assert res_overwrite.returncode == 0, res_overwrite.stderr
    assert expected_a.read_bytes() != sentinel
    assert_valid_epub_zip(expected_a.read_bytes(), require_stored_media=True)


def test_cli_dry_run_checks_drm_and_conflicts_without_writes(tmp_path: Path) -> None:
    valid_src = tmp_path / "valid.epub"
    drm_src = tmp_path / "drm.epub"
    valid_src.write_bytes(build_minimal_epub3())
    drm_src.write_bytes(build_drm_epub("encryption"))

    out_dir = tmp_path / "dry_out"

    # 1. Clean dry-run -> exit 0, zero files written, directory not created.
    res_ok = _run_cli(
        "optimize", str(valid_src), "--output-dir", str(out_dir), "--dry-run", "--json"
    )
    assert res_ok.returncode == 0, res_ok.stderr
    data_ok = json.loads(res_ok.stdout)
    assert data_ok["dry_run"] is True
    assert data_ok["has_conflicts"] is False
    assert data_ok["errors"] == []
    assert len(data_ok["plan"]["entries"]) == 1
    assert not out_dir.exists()

    # 2. Pre-flight conflict in dry-run -> exit 2, existing file untouched.
    planned_out = Path(data_ok["plan"]["entries"][0]["planned_output_path"])
    planned_out.parent.mkdir(parents=True, exist_ok=True)
    planned_out.write_bytes(b"existing")

    res_conflict = _run_cli(
        "optimize",
        str(valid_src),
        "--output-dir",
        str(out_dir),
        "--dry-run",
        "--on-conflict",
        "fail",
        "--json",
    )
    assert res_conflict.returncode == 2
    data_conflict = json.loads(res_conflict.stdout)
    assert data_conflict["has_conflicts"] is True
    assert planned_out.read_bytes() == b"existing"

    # 3. DRM-only dry-run -> exit 3.
    res_drm = _run_cli(
        "optimize",
        str(drm_src),
        "--output-dir",
        str(tmp_path / "drm_out"),
        "--dry-run",
        "--json",
    )
    assert res_drm.returncode == 3
    data_drm = json.loads(res_drm.stdout)
    assert len(data_drm["errors"]) == 1
    assert data_drm["errors"][0]["error_code"] == "DRM_PROTECTED"
    assert not (tmp_path / "drm_out").exists()


def test_cli_batch_parallel_jobs_and_fault_isolation(tmp_path: Path) -> None:
    src1 = tmp_path / "01_epub2.epub"
    src2 = tmp_path / "02_epub3.epub"
    src3 = tmp_path / "03_kepub.kepub.epub"
    src_drm = tmp_path / "04_drm.epub"
    src_corrupt = tmp_path / "05_corrupt.epub"
    src_unsupported = tmp_path / "06_notes.pdf"

    src1.write_bytes(build_minimal_epub2())
    src2.write_bytes(build_minimal_epub3())
    src3.write_bytes(build_kepub_epub())
    src_drm.write_bytes(build_drm_epub("rights"))
    src_corrupt.write_bytes(b"not a valid zip archive")
    src_unsupported.write_bytes(b"%PDF-1.7 fake")

    out_dir = tmp_path / "parallel_out"

    # Mixed batch with --jobs 2: valid books commit cleanly, failed books isolated, exit code 1.
    res_mixed = _run_cli(
        "optimize",
        str(src1),
        str(src2),
        str(src3),
        str(src_drm),
        str(src_corrupt),
        "--output-dir",
        str(out_dir),
        "--jobs",
        "2",
        "--json",
    )
    assert res_mixed.returncode == 1, res_mixed.stderr
    summary = BatchSummary.from_dict(json.loads(res_mixed.stdout))
    assert summary.total == 5
    assert summary.succeeded == 3
    assert summary.failed == 2
    assert summary.skipped == 0

    # Results must stay in deterministic input order despite parallel execution.
    assert [Path(item.input_path).name for item in summary.results] == [
        "01_epub2.epub",
        "02_epub3.epub",
        "03_kepub.kepub.epub",
        "04_drm.epub",
        "05_corrupt.epub",
    ]
    assert summary.results[3].error_code is ErrorCode.DRM_PROTECTED
    assert summary.results[4].error_code is ErrorCode.CORRUPT_ARCHIVE

    for ok_item in summary.results[:3]:
        assert ok_item.success is True
        assert ok_item.output_path is not None
        out_path = Path(ok_item.output_path)
        assert out_path.is_file()
        assert_valid_epub_zip(out_path.read_bytes(), require_stored_media=True)
        assert_opf_manifest_and_spine_valid(out_path.read_bytes())

    assert not list(out_dir.glob(".epubslim-*.tmp"))

    # All inputs rejected due to DRM or unsupported format -> exit code 3.
    res_all_rejected = _run_cli(
        "optimize",
        str(src_drm),
        str(src_unsupported),
        "--output-dir",
        str(tmp_path / "rejected_out"),
        "--json",
    )
    assert res_all_rejected.returncode == 3
    rejected_summary = BatchSummary.from_dict(json.loads(res_all_rejected.stdout))
    assert rejected_summary.total == 2
    assert rejected_summary.failed == 2
    assert {r.error_code for r in rejected_summary.results} == {
        ErrorCode.DRM_PROTECTED,
        ErrorCode.UNSUPPORTED_FORMAT,
    }


def test_cli_cancellation_exit_130_and_zero_temp_artifacts(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    scratch_dir = tmp_path / "scratch"
    scratch_dir.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(scratch_dir))

    src = tmp_path / "cancel_me.epub"
    out_file = tmp_path / "cancel_out.epub"
    raw = build_minimal_epub3()
    src.write_bytes(raw)

    real_process_epub = pipeline_mod.process_epub

    def _interrupt_mid_run(
        input_path: str | Path,
        output_path: str | Path,
        options=None,
        progress_callback=None,
        **kwargs,
    ) -> OptimizationReport:
        def _cancel_cb(ev: ProgressEvent) -> None:
            if progress_callback is not None:
                progress_callback(ev)
            if ev.step_id == "package":
                raise KeyboardInterrupt("simulated SIGINT")

        return real_process_epub(
            input_path,
            output_path,
            options,
            progress_callback=_cancel_cb,
            **kwargs,
        )

    import epubslim.engine.batch as batch_mod

    monkeypatch.setattr(batch_mod, "process_epub", _interrupt_mid_run)

    exit_code = cli_main(["optimize", str(src), "--output", str(out_file)])
    assert exit_code == 130
    assert not out_file.exists()
    assert not list(tmp_path.glob(".epubslim-*.tmp"))
    assert not list(scratch_dir.glob("epubslim-work-*"))
    assert src.read_bytes() == raw

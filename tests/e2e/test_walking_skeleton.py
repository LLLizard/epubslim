"""End-to-end tests for pipeline pass-through, inspection, and Pyodide web bundle boundary."""

from __future__ import annotations

import base64
import importlib.util
import io
import json
import os
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

import pytest
from tests.testkit import (
    assert_opf_manifest_and_spine_valid,
    assert_toc_targets_resolve,
    assert_valid_epub_zip,
    assert_valid_xhtml_documents,
    build_complex_css_tables_footnotes_epub,
    build_drm_epub,
    build_font_obfuscation_epub,
    build_kepub_epub,
    build_minimal_epub2,
    build_minimal_epub3,
    build_oversized_chapter_epub,
    build_xxe_epub,
    build_zip_slip_epub,
)

from epubslim.core.contracts import (
    ErrorCode,
    MetadataOptions,
    ProcessingOptions,
    ProgressEvent,
    StructureOptions,
)
from epubslim.engine.pipeline import inspect_epub, process_epub
from epubslim.web.api import MAX_FILE_SIZE, inspect_upload

pytestmark = pytest.mark.e2e

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
BUILD_WEB_SCRIPT = REPO_ROOT / "scripts" / "build_web.py"
VERIFY_SCRIPT = REPO_ROOT / "scripts" / "verify.py"


def test_passthrough_epub2_and_epub3_structure_and_stored_media(tmp_path: Path) -> None:
    for label, raw_bytes, expect_nav in (
        ("epub2.epub", build_minimal_epub2(), False),
        ("epub3.epub", build_minimal_epub3(), True),
    ):
        src = tmp_path / label
        out_first = tmp_path / f"out1_{label}"
        out_second = tmp_path / f"out2_{label}"
        src.write_bytes(raw_bytes)

        inspected = inspect_epub(src, include_cover_b64=True)
        assert inspected.error_code is ErrorCode.OK
        assert inspected.has_drm is False
        assert inspected.is_kepub is False
        assert inspected.diagnostics.chapter_count == 2
        assert inspected.diagnostics.image_count == 1
        assert inspected.diagnostics.has_toc_ncx is True
        assert inspected.diagnostics.has_nav_xhtml is expect_nav
        assert inspected.metadata.cover_data_b64 is not None

        events: list[ProgressEvent] = []
        report1 = process_epub(src, out_first, ProcessingOptions(), events.append)
        report2 = process_epub(src, out_second, ProcessingOptions())

        assert report1.success is True
        assert report2.success is True
        assert report1.error_code is ErrorCode.OK
        assert report1.original_size == len(raw_bytes)
        assert report1.optimized_size == out_first.stat().st_size
        assert report1.stats.zip_stored_media_count == 1
        assert [e.percent for e in events] == sorted(e.percent for e in events)
        assert events[-1].percent == 100

        # Source file must remain completely untouched.
        assert src.read_bytes() == raw_bytes

        # Deterministic output bytes across runs.
        out_bytes = out_first.read_bytes()
        assert out_bytes == out_second.read_bytes()

        # Real structural EPUB assertions (mimetype first, raster ZIP_STORED, XML ZIP_DEFLATED).
        assert_valid_epub_zip(out_bytes, require_stored_media=True)
        assert_opf_manifest_and_spine_valid(out_bytes)
        assert_valid_xhtml_documents(out_bytes)
        assert_toc_targets_resolve(out_bytes)

    # Guarantee zero leftover temp files in destination directory.
    assert not list(tmp_path.glob(".epubslim-*.tmp"))


def test_passthrough_preserves_series_filename_after_calibre_strip(tmp_path: Path) -> None:
    src = tmp_path / "asimov.epub"
    out = tmp_path / "out.epub"
    src.write_bytes(build_minimal_epub2())

    opts = ProcessingOptions(
        metadata=MetadataOptions(
            clean_store_metadata=True,
            filename_format="custom",
            filename_template="{series} #{series_index} - {title}",
            edits={"author": "I. Asimov"},
        ),
        structure=StructureOptions(store_compressed_media_uncompressed=True),
    )

    report = process_epub(src, out, opts)
    assert report.success is True
    assert report.output_filename == "Fondazione #1 - Minimal EPUB 2.epub"
    assert report.stats.metadata_items_stripped >= 2

    # Verify Calibre series tags were genuinely stripped from the packaged OPF XML.
    with zipfile.ZipFile(out, "r") as zf:
        opf_bytes = zf.read("OEBPS/content.opf")
    assert b"calibre:series" not in opf_bytes
    assert b"I. Asimov" in opf_bytes


def test_inspect_and_process_kepub_accepted(tmp_path: Path) -> None:
    src = tmp_path / "story.kepub.epub"
    out = tmp_path / "story_out.epub"
    raw = build_kepub_epub()
    src.write_bytes(raw)

    inspected = inspect_epub(src)
    assert inspected.error_code is ErrorCode.OK
    assert inspected.is_kepub is True
    assert inspected.metadata.title == "Kobo Edition Book"

    web_inspected = inspect_upload(str(src), "story.kepub.epub", len(raw))
    assert web_inspected["error_code"] == ErrorCode.OK.value
    assert web_inspected["is_kepub"] is True

    report = process_epub(src, out, ProcessingOptions(original_filename="story.kepub.epub"))
    assert report.success is True
    assert report.output_filename == "Kobo Author - Kobo Edition Book.epub"
    assert_valid_epub_zip(out.read_bytes(), require_stored_media=True)


def test_drm_rejected_and_font_obfuscation_allowed(tmp_path: Path) -> None:
    for kind in ("rights", "encryption"):
        drm_path = tmp_path / f"drm_{kind}.epub"
        out_path = tmp_path / f"drm_{kind}_out.epub"
        drm_path.write_bytes(build_drm_epub(kind))

        inspected = inspect_epub(drm_path)
        assert inspected.has_drm is True
        assert inspected.error_code is ErrorCode.DRM_PROTECTED

        report = process_epub(drm_path, out_path, ProcessingOptions())
        assert report.success is False
        assert report.error_code is ErrorCode.DRM_PROTECTED
        assert not out_path.exists()

    obf_path = tmp_path / "obf_font.epub"
    obf_out = tmp_path / "obf_font_out.epub"
    obf_path.write_bytes(build_font_obfuscation_epub())

    inspected_obf = inspect_epub(obf_path)
    assert inspected_obf.has_drm is False
    assert inspected_obf.error_code is ErrorCode.OK
    assert inspected_obf.diagnostics.font_count == 1

    report_obf = process_epub(obf_path, obf_out, ProcessingOptions())
    assert report_obf.success is True
    assert_valid_epub_zip(obf_out.read_bytes(), require_stored_media=True)


def test_zip_slip_decompression_bomb_xxe_and_inplace_guard(tmp_path: Path) -> None:
    # 1. Zip-slip archive must be blocked before any file escapes.
    slip_src = tmp_path / "slip.epub"
    slip_out = tmp_path / "slip_out.epub"
    slip_src.write_bytes(build_zip_slip_epub())

    slip_inspect = inspect_epub(slip_src)
    assert slip_inspect.error_code is ErrorCode.UNSAFE_ARCHIVE_PATH

    slip_report = process_epub(slip_src, slip_out, ProcessingOptions())
    assert slip_report.success is False
    assert slip_report.error_code is ErrorCode.UNSAFE_ARCHIVE_PATH
    assert not slip_out.exists()
    assert not (tmp_path / "escaped.txt").exists()

    # 2. Decompression bomb exceeding configured limit must abort cleanly.
    bomb_src = tmp_path / "bomb.epub"
    bomb_out = tmp_path / "bomb_out.epub"
    with zipfile.ZipFile(bomb_src, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("mimetype", b"application/epub+zip", compress_type=zipfile.ZIP_STORED)
        zf.writestr("OEBPS/huge.txt", b"0" * (256 * 1024))

    bomb_report = process_epub(
        bomb_src,
        bomb_out,
        ProcessingOptions(),
        max_uncompressed_bytes=64 * 1024,
    )
    assert bomb_report.success is False
    assert bomb_report.error_code is ErrorCode.CORRUPT_ARCHIVE
    assert not bomb_out.exists()

    # 3. XXE archive parses safely without expanding external entities.
    xxe_src = tmp_path / "xxe.epub"
    xxe_out = tmp_path / "xxe_out.epub"
    xxe_src.write_bytes(build_xxe_epub())
    xxe_report = process_epub(xxe_src, xxe_out, ProcessingOptions())
    assert xxe_report.success is True
    assert_valid_epub_zip(xxe_out.read_bytes(), require_stored_media=True)

    # 4. In-place overwrite must be refused and leave source intact.
    orig_bytes = xxe_src.read_bytes()
    inplace_report = process_epub(xxe_src, xxe_src, ProcessingOptions())
    assert inplace_report.success is False
    assert inplace_report.error_code is ErrorCode.OUTPUT_COLLISION
    assert xxe_src.read_bytes() == orig_bytes

    assert not list(tmp_path.glob(".epubslim-*.tmp"))


def test_web_bundle_build_and_pyodide_import_boundary(tmp_path: Path) -> None:
    dist_dir = tmp_path / "dist"
    proc = subprocess.run(
        [sys.executable, str(BUILD_WEB_SCRIPT), "--output-dir", str(dist_dir)],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"build_web.py failed:\n{proc.stdout}\n{proc.stderr}"

    assert (dist_dir / "index.html").is_file()
    assert (dist_dir / "static").is_dir()
    assert (dist_dir / "_headers").is_file()
    assert (dist_dir / ".nojekyll").is_file()

    manifest_path = dist_dir / "py" / "manifest.json"
    assert manifest_path.is_file()
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert isinstance(manifest, list) and len(manifest) > 0
    assert manifest == sorted(manifest)
    assert "epubslim/web/api.py" in manifest
    assert "epubslim/core/metadata.py" in manifest
    assert "epubslim/engine/pipeline.py" in manifest

    for rel in manifest:
        assert "\\" not in rel
        assert rel.startswith("epubslim/")
        assert "/cli/" not in rel
        assert "/tests/" not in rel
        assert not rel.endswith("/__main__.py")
        assert not rel.endswith("/batch.py")
        assert "__pycache__" not in rel
        assert (dist_dir / "py" / Path(*rel.split("/"))).is_file()

    # Smoke-test importing and running epubslim.web.api strictly from dist/py (no src/ on sys.path).
    sample_in = tmp_path / "sample.kepub.epub"
    sample_out = tmp_path / "sample_out.epub"
    bundle_zip = tmp_path / "download_all.zip"
    sample_bytes = build_kepub_epub()
    sample_in.write_bytes(sample_bytes)

    probe_script = f"""
import json, sys
from pathlib import Path

py_root = str(Path({str(dist_dir / "py")!r}).resolve())
repo_root = Path({str(REPO_ROOT)!r}).resolve()
src_root = (repo_root / "src").resolve()

# Remove editable-install hooks and repo/src paths so epubslim loads strictly from dist/py.
sys.meta_path = [
    finder for finder in sys.meta_path
    if "editable" not in type(finder).__name__.lower()
    and "epubslim" not in repr(finder).lower()
]
filtered_path = []
for entry in sys.path:
    if not entry:
        continue
    resolved = Path(entry).resolve()
    if resolved in (repo_root, src_root):
        continue
    filtered_path.append(entry)
sys.path = [py_root] + filtered_path

import epubslim.web.api as api

assert Path(api.__file__).resolve().is_relative_to(Path(py_root)), api.__file__
for forbidden in ("epubslim.cli", "epubslim.engine.batch", "multiprocessing"):
    assert forbidden not in sys.modules, f"Forbidden module imported: {{forbidden}}"

profiles = api.list_profiles()
assert len(profiles["devices"]) == 3
assert len(profiles["presets"]) == 5
assert "firmwares" not in profiles
assert profiles["default_preset"] == "balanced"

valid = api.validate_options({{"device": "x4_classic", "preset": "balanced"}})
assert valid["valid"] is True

invalid_fw = api.validate_options({{"device": "x4_classic", "firmware": "stock"}})
assert invalid_fw["valid"] is False
assert invalid_fw["error_code"] == "INVALID_OPTIONS"

invalid = api.validate_options(
    {{"metadata": {{"filename_format": "custom", "filename_template": ""}}}}
)
assert invalid["valid"] is False
assert invalid["error_code"] == "INVALID_OPTIONS"

too_large = api.inspect_upload({str(sample_in)!r}, "big.epub", {MAX_FILE_SIZE + 1})
assert too_large["error_code"] == "FILE_TOO_LARGE"

inspected = api.inspect_upload({str(sample_in)!r}, "sample.kepub.epub", {len(sample_bytes)})
assert inspected["error_code"] == "OK"
assert inspected["is_kepub"] is True

events = []
report = api.run_process(
    {str(sample_in)!r},
    {str(sample_out)!r},
    "sample.kepub.epub",
    {{"device": "x4_classic", "preset": "balanced"}},
    progress_callback=events.append,
)
assert report["success"] is True
assert report["output_filename"] == "Kobo Author - Kobo Edition Book.epub"
assert events and events[-1]["percent"] == 100

api.build_zip([({str(sample_out)!r}, report["output_filename"])], {str(bundle_zip)!r})
print(json.dumps({{"ok": True, "modules": len(sys.modules)}}))
"""
    env = dict(os.environ)
    env.pop("PYTHONPATH", None)
    probe = subprocess.run(
        [sys.executable, "-c", probe_script],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert probe.returncode == 0, f"Pyodide boundary probe failed:\n{probe.stdout}\n{probe.stderr}"
    assert json.loads(probe.stdout.strip())["ok"] is True

    with zipfile.ZipFile(bundle_zip, "r") as zf:
        assert zf.namelist() == ["Kobo Author - Kobo Edition Book.epub"]


def test_pipeline_handles_lowercase_meta_inf_container(tmp_path: Path) -> None:
    src = tmp_path / "lowercase_container.epub"
    out = tmp_path / "lowercase_container_out.epub"

    # Rewrite a valid EPUB so META-INF/container.xml is stored in lowercase.
    base_bytes = build_minimal_epub2()
    with zipfile.ZipFile(src, "w") as out_zf:
        from io import BytesIO

        with zipfile.ZipFile(BytesIO(base_bytes), "r") as in_zf:
            for info in in_zf.infolist():
                data = in_zf.read(info.filename)
                arcname = (
                    "meta-inf/container.xml"
                    if info.filename.lower() == "meta-inf/container.xml"
                    else info.filename
                )
                out_zf.writestr(arcname, data, compress_type=info.compress_type)

    inspected = inspect_epub(src)
    assert inspected.error_code is ErrorCode.OK
    assert inspected.metadata.title == "Minimal EPUB 2"

    report = process_epub(src, out, ProcessingOptions())
    assert report.success is True
    assert report.error_code is ErrorCode.OK

    out_bytes = out.read_bytes()
    assert_valid_epub_zip(out_bytes, require_stored_media=True)
    assert_opf_manifest_and_spine_valid(out_bytes)
    with zipfile.ZipFile(out, "r") as zf:
        names = zf.namelist()
        assert names[0] == "mimetype"
        assert names[1] == "META-INF/container.xml"
        assert "meta-inf/container.xml" not in names


def test_process_epub_maps_unexpected_exception_to_internal_error_and_cleans_temp(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    scratch_dir = tmp_path / "scratch"
    scratch_dir.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(scratch_dir))

    src = tmp_path / "fault.epub"
    out = tmp_path / "fault_out.epub"
    raw_bytes = build_minimal_epub3()
    src.write_bytes(raw_bytes)

    saw_work_dir = False

    def _fail_mid_pipeline(ev: ProgressEvent) -> None:
        nonlocal saw_work_dir
        if ev.step_id == "package":
            saw_work_dir = bool(list(scratch_dir.glob("epubslim-work-*")))
            raise RuntimeError("simulated internal pipeline crash")

    report = process_epub(src, out, ProcessingOptions(), progress_callback=_fail_mid_pipeline)

    assert saw_work_dir is True
    assert report.success is False
    assert report.error_code is ErrorCode.INTERNAL_ERROR
    assert report.error_message is not None
    assert "simulated internal pipeline crash" in report.error_message
    assert report.original_size == len(raw_bytes)
    assert not out.exists()
    assert not list(scratch_dir.glob("epubslim-work-*"))
    assert not list(tmp_path.glob(".epubslim-*.tmp"))
    assert src.read_bytes() == raw_bytes


def test_inspect_epub_case_insensitive_zip_member_lookups(tmp_path: Path) -> None:
    src = tmp_path / "mixed_case_members.epub"
    base_bytes = build_minimal_epub3()
    expected_cover_bytes = b""

    with (
        zipfile.ZipFile(io.BytesIO(base_bytes), "r") as in_zf,
        zipfile.ZipFile(src, "w") as out_zf,
    ):
        for info in in_zf.infolist():
            data = in_zf.read(info.filename)
            arcname = info.filename
            if info.filename == "OEBPS/text/ch01.xhtml":
                arcname = "OEBPS/TEXT/CH01.XHTML"
                data = data.replace(
                    b"<p>",
                    b'<p><span class="koboSpan" id="kobo.1.1">',
                    1,
                ).replace(b"</p>", b"</span></p>", 1)
            elif info.filename == "OEBPS/text/ch02.xhtml":
                arcname = "OEBPS/TEXT/CH02.XHTML"
            elif info.filename == "OEBPS/toc.ncx":
                arcname = "OEBPS/TOC.NCX"
            elif info.filename == "OEBPS/nav.xhtml":
                arcname = "OEBPS/NAV.XHTML"
            elif info.filename == "OEBPS/images/cover.jpg":
                arcname = "OEBPS/IMAGES/COVER.JPG"
                expected_cover_bytes = data
            out_zf.writestr(arcname, data, compress_type=info.compress_type)

    assert expected_cover_bytes
    inspected = inspect_epub(src, include_cover_b64=True)
    assert inspected.error_code is ErrorCode.OK
    assert inspected.has_drm is False
    assert inspected.diagnostics.chapter_count == 2
    assert inspected.diagnostics.max_chapter_kb > 0
    assert inspected.diagnostics.has_toc_ncx is True
    assert inspected.diagnostics.has_nav_xhtml is True
    assert inspected.is_kepub is True
    assert inspected.metadata.cover_data_b64 is not None
    assert base64.b64decode(inspected.metadata.cover_data_b64) == expected_cover_bytes


def test_verify_runner_full_no_duplicate_pytest_and_no_stale_fallbacks(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    verify_source = VERIFY_SCRIPT.read_text(encoding="utf-8")
    assert "not yet scaffolded" not in verify_source

    spec = importlib.util.spec_from_file_location("epubslim_verify_runner", VERIFY_SCRIPT)
    assert spec is not None and spec.loader is not None
    verify_mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = verify_mod
    try:
        spec.loader.exec_module(verify_mod)

        parser = verify_mod.build_parser()

        fast_steps = verify_mod.plan_steps(parser.parse_args(["--fast"]), sys.executable)
        fast_pytest = [s for s in fast_steps if s.cmd and "pytest" in s.cmd]
        assert len(fast_pytest) == 1
        assert "tests/unit" in fast_pytest[0].cmd

        std_steps = verify_mod.plan_steps(parser.parse_args([]), sys.executable)
        std_pytest = [s for s in std_steps if s.cmd and "pytest" in s.cmd]
        assert len(std_pytest) == 2
        assert "tests/unit" in std_pytest[0].cmd
        assert "tests/e2e" in std_pytest[1].cmd
        assert any(s.name == "web bundle build" for s in std_steps)

        full_steps = verify_mod.plan_steps(parser.parse_args(["--full"]), sys.executable)
        full_names = [s.name for s in full_steps]
        full_pytest = [s for s in full_steps if s.cmd and "pytest" in s.cmd]
        assert len(full_pytest) == 1
        assert full_pytest[0].name == "full test suite"
        assert "tests" in full_pytest[0].cmd
        assert "unit tests" not in full_names
        assert "e2e tests" not in full_names
        assert "web bundle build" in full_names
        assert "preset matrix validation" in full_names

        sec_steps = verify_mod.plan_steps(parser.parse_args(["--security"]), sys.executable)
        assert [s.name for s in sec_steps] == [
            "static security & boundaries",
            "runtime deps & MIT license",
            "pip-audit",
        ]

        full_sec_steps = verify_mod.plan_steps(
            parser.parse_args(["--full", "--security"]), sys.executable
        )
        full_sec_pytest = [s for s in full_sec_steps if s.cmd and "pytest" in s.cmd]
        assert len(full_sec_pytest) == 1
        assert "pip-audit" in [s.name for s in full_sec_steps]

        # Missing E2E directory or build_web.py must fail explicitly (no green fallback).
        monkeypatch.setattr(verify_mod, "E2E_TESTS_DIR", tmp_path / "missing_e2e")
        monkeypatch.setattr(verify_mod, "BUILD_WEB_SCRIPT", tmp_path / "missing_build_web.py")

        missing_std = {
            s.name: s for s in verify_mod.plan_steps(parser.parse_args([]), sys.executable)
        }
        assert verify_mod._execute_step(missing_std["e2e tests"]).passed is False
        assert verify_mod._execute_step(missing_std["web bundle build"]).passed is False

        missing_full = {
            s.name: s for s in verify_mod.plan_steps(parser.parse_args(["--full"]), sys.executable)
        }
        assert verify_mod._execute_step(missing_full["web bundle build"]).passed is False
        assert verify_mod._execute_step(missing_full["full test suite"]).passed is False
    finally:
        sys.modules.pop(spec.name, None)


def test_single_open_extract_and_inventory_preserves_zip_slip_and_determinism(
    tmp_path: Path,
) -> None:
    # 1. Zip-slip and DRM guards remain enforced under single-open extraction.
    evil_zip = tmp_path / "zip_slip.epub"
    evil_zip.write_bytes(build_zip_slip_epub())
    evil_out = tmp_path / "zip_slip_out.epub"
    evil_report = process_epub(evil_zip, evil_out, ProcessingOptions())
    assert evil_report.success is False
    assert evil_report.error_code is ErrorCode.UNSAFE_ARCHIVE_PATH
    assert not evil_out.exists()

    drm_zip = tmp_path / "drm.epub"
    drm_zip.write_bytes(build_drm_epub())
    drm_out = tmp_path / "drm_out.epub"
    drm_report = process_epub(drm_zip, drm_out, ProcessingOptions())
    assert drm_report.success is False
    assert drm_report.error_code is ErrorCode.DRM_PROTECTED
    assert not drm_out.exists()

    # 2. Complex CSS/fonts/tables + oversized chapter split produce bit-identical deterministic
    #    outputs across consecutive runs using the in-memory work_files & css_contents pipeline.
    for label, fixture_bytes, opts in (
        (
            "complex_css.epub",
            build_complex_css_tables_footnotes_epub(),
            ProcessingOptions(),
        ),
        (
            "oversized_split.epub",
            build_oversized_chapter_epub(),
            ProcessingOptions(
                structure=StructureOptions(split_large_chapters=True, chapter_max_kb=10),
            ),
        ),
    ):
        src = tmp_path / label
        out_a = tmp_path / f"a_{label}"
        out_b = tmp_path / f"b_{label}"
        src.write_bytes(fixture_bytes)

        rep_a = process_epub(src, out_a, opts)
        rep_b = process_epub(src, out_b, opts)
        assert rep_a.success is True, rep_a.error_message
        assert rep_b.success is True, rep_b.error_message
        assert rep_a.to_dict() == rep_b.to_dict()

        bytes_a = out_a.read_bytes()
        bytes_b = out_b.read_bytes()
        assert bytes_a == bytes_b
        assert_valid_epub_zip(bytes_a, require_stored_media=True)
        assert_opf_manifest_and_spine_valid(bytes_a)
        assert_valid_xhtml_documents(bytes_a)
        assert_toc_targets_resolve(bytes_a)

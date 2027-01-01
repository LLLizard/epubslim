"""Pre-release omnibus stress tests, cancellation cleanup, and static deploy readiness."""

from __future__ import annotations

import functools
import http.server
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path
from typing import Any

import pytest
from PIL import Image
from tests.testkit import (
    AssetSpec,
    ChapterSpec,
    EpubSpec,
    NavEntry,
    RawEntrySpec,
    assert_image_dimensions_within,
    assert_jpeg_is_baseline_sof0,
    assert_multilingual_text_preserved,
    assert_opf_manifest_and_spine_valid,
    assert_toc_targets_resolve,
    assert_valid_epub_zip,
    assert_valid_xhtml_documents,
    build_epub_bytes,
    build_minimal_epub3,
    build_oversized_chapter_epub,
    make_jpeg_bytes,
    make_png_bytes,
    make_spread_jpeg_bytes,
)

from epubslim.core.contracts import (
    ConflictPolicy,
    DeviceId,
    ErrorCode,
    ImageMode,
    ImageOptions,
    PresetId,
    ProcessingOptions,
    ProgressEvent,
    StructureOptions,
)
from epubslim.core.profiles import get_device_profile, resolve_processing_options
from epubslim.engine.batch import discover_inputs, prepare_batch_plan, run_batch
from epubslim.engine.pipeline import process_epub

pytestmark = pytest.mark.e2e

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
BUILD_WEB_SCRIPT = REPO_ROOT / "scripts" / "build_web.py"


def _build_omnibus_stress_epub() -> bytes:
    """Build a deterministic omnibus EPUB exercising every pipeline transform at once."""
    ch1_malformed_kobo_mojibake = (
        "<html><head><title>Capitolo Omnibus</title>"
        '<link rel="stylesheet" type="text/css" href="../styles/main.css"/>'
        '<script type="text/javascript">window.bad = true;</script>'
        "</head><body>"
        "<h1>Capitolo Uno"
        '<p><span class="koboSpan" id="kobo.1.1">'
        "PerchÃ© lâ€™estate Ã¨ cosÃ¬ calda â€” disse davanti al caffÃ¨ di cittÃ\xa0."
        "</span> "
        '<a epub:type="noteref" href="#fn1" id="ref1">1</a> '
        '<a href="ch04_oversized.xhtml#sec-30">Vai alla Sezione 30</a>'
        "<br>"
        '<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" '
        'viewBox="0 0 1800 2400">'
        '<image width="1800" height="2400" xlink:href="../images/photo_hi.jpg"/>'
        "</svg>"
        "<table>"
        "<tr><th>Col A</th><th>Col B</th><th>Col C</th>"
        "<th>Col D</th><th>Col E</th><th>Col F</th></tr>"
        '<tr><td rowspan="2">R1</td><td colspan="2">Span</td>'
        "<td>D1</td><td>E1</td><td>F1</td></tr>"
        "<tr><td>B2</td><td>C2</td><td>D2</td><td>E2</td><td>F2</td></tr>"
        "</table>"
        '<aside epub:type="footnote" id="fn1">'
        '<p><span id="fn-inline">Nota esplicativa per il lettore.</span></p>'
        "</aside>"
        '<audio src="../media/clip.mp3">Audio</audio>'
        "</body></html>"
    ).encode()

    ch2_cjk = (
        "<h1><ruby>漢字<rt>かんじ</rt></ruby>の章</h1>\n"
        '<p class="vertical-note">縦書きと<ruby>日本語<rt>にほんご</rt></ruby>のテスト本文。</p>\n'
    )

    ch3_rtl = (
        "<h1>الفصل الثالث</h1>\n"
        '<p dir="rtl">هذا نص عربي للتحقق من الحفاظ على اتجاه القراءة من اليمين إلى اليسار.</p>\n'
    )

    para = (
        "Nel mezzo del cammin di nostra vita mi ritrovai per una selva oscura, "
        "che la diritta via era smarrita. Questo paragrafo ripetuto garantisce "
        "il superamento deterministico della soglia di suddivisione capitolo su e-ink. "
    ) * 10
    oversized_parts = [
        '<h1 id="oversized-top">Capitolo Lungo Omnibus</h1>',
        '<p><img src="../images/spread.jpg" alt="Double page spread"/></p>',
        '<p><img src="../images/diagram.png" alt="Diagram"/></p>',
    ]
    for idx in range(1, 56):
        oversized_parts.append(
            f'<section id="sec-{idx}"><h2>Sezione {idx}</h2><p>{para}</p><p>{para}</p></section>'
        )
    ch4_oversized = "\n".join(oversized_parts)

    css = (
        b"@font-face { font-family: 'CustomBook'; src: url('../fonts/custom.ttf'); }\n"
        b"body { font-family: 'CustomBook', serif; font-size: 16px; margin: 20px; }\n"
        b".unused-ghost { color: red; background-image: url('../images/css_orphan.jpg'); }\n"
        b".bg-banner { background-image: url('../images/css_orphan.jpg'); }\n"
        b".vertical-note { writing-mode: vertical-rl; }\n"
    )

    assets = (
        AssetSpec(
            href="fonts/custom.ttf",
            data=b"\x00\x01\x00\x00FAKE_TTF_FONT_DATA" * 64,
            media_type="font/ttf",
            id="font-custom",
        ),
        AssetSpec(
            href="images/photo_hi.jpg",
            data=make_jpeg_bytes(1600, 2200, progressive=True, quality=92),
            media_type="image/jpeg",
            id="img-photo",
        ),
        AssetSpec(
            href="images/spread.jpg",
            data=make_spread_jpeg_bytes(1600, 1000, quality=90),
            media_type="image/jpeg",
            id="img-spread",
        ),
        AssetSpec(
            href="images/diagram.png",
            data=make_png_bytes(900, 700, mode="RGB", color=(40, 120, 200)),
            media_type="image/png",
            id="img-diagram",
        ),
        AssetSpec(
            href="images/css_orphan.jpg",
            data=make_jpeg_bytes(400, 400, quality=85),
            media_type="image/jpeg",
            id="img-css-orphan",
        ),
        AssetSpec(
            href="images/unused_orphan.jpg",
            data=make_jpeg_bytes(320, 320, quality=85),
            media_type="image/jpeg",
            id="img-unused-orphan",
        ),
        AssetSpec(
            href="scripts/app.js",
            data=b"console.log('strip me');",
            media_type="application/javascript",
            id="script-1",
        ),
        AssetSpec(
            href="media/clip.mp3",
            data=b"ID3FAKEAUDIO",
            media_type="audio/mpeg",
            id="audio-1",
        ),
        AssetSpec(
            href="styles/page-template.xpgt",
            data=b"<ade:template xmlns:ade='http://ns.adobe.com/2006/ade'/>",
            media_type="application/vnd.adobe-page-template+xml",
            id="xpgt-1",
        ),
    )

    raw_entries = (
        RawEntrySpec(arcname="__MACOSX/._content.opf", data=b"appledouble"),
        RawEntrySpec(arcname="OEBPS/.DS_Store", data=b"\x00\x00\x00\x01Bud1"),
        RawEntrySpec(arcname="iTunesMetadata.plist", data=b"<plist/>"),
    )

    spec = EpubSpec(
        version="3.0",
        title="Omnibus Stress Test",
        author="Audit Author",
        language="it",
        extra_metadata_xml=(
            '<meta property="belongs-to-collection" id="c1">Omnibus Saga</meta>\n'
            '<meta refines="#c1" property="group-position">2</meta>'
        ),
        chapters=(
            ChapterSpec(
                href="text/ch01_kobo.xhtml",
                title="Capitolo Uno",
                raw_bytes=ch1_malformed_kobo_mojibake,
            ),
            ChapterSpec(
                href="text/ch02_cjk.xhtml",
                title="漢字の章",
                body_xhtml=ch2_cjk,
                lang="ja",
            ),
            ChapterSpec(
                href="text/ch03_rtl.xhtml",
                title="الفصل الثالث",
                body_xhtml=ch3_rtl,
                lang="ar",
                direction="rtl",
            ),
            ChapterSpec(
                href="text/ch04_oversized.xhtml",
                title="Capitolo Lungo Omnibus",
                body_xhtml=ch4_oversized,
                lang="it",
            ),
        ),
        stylesheets=(
            AssetSpec(
                href="styles/main.css",
                data=css,
                media_type="text/css",
                id="css-main",
            ),
        ),
        assets=assets,
        raw_entries=raw_entries,
        nav_entries=(
            NavEntry(
                title="Capitolo Uno",
                href="TEXT/CH01_KOBO.XHTML#ghost-anchor",
                children=(
                    NavEntry(title="CJK Chapter", href="text/ch02_cjk.xhtml"),
                    NavEntry(title="RTL Chapter", href="text/ch03_rtl.xhtml"),
                ),
            ),
            NavEntry(
                title="Capitolo Lungo",
                href="text/ch04_oversized.xhtml#sec-35",
            ),
            NavEntry(title="Dead Entry", href="text/does_not_exist.xhtml"),
        ),
    )
    return build_epub_bytes(spec)


@pytest.mark.stress
def test_stress_omnibus_full_device_preset_matrix(tmp_path: Path) -> None:
    """Validate omnibus EPUB invariants across every DeviceId x PresetId combination."""
    omnibus_bytes = _build_omnibus_stress_epub()
    in_epub = tmp_path / "omnibus.kepub.epub"
    in_epub.write_bytes(omnibus_bytes)

    combos = [(device, preset) for device in DeviceId for preset in PresetId]
    assert len(combos) == 15  # 3 devices x 5 presets

    for device, preset in combos:
        profile = get_device_profile(device)
        opts = resolve_processing_options(preset=preset, device=device)
        out_epub = tmp_path / f"out_{device.value}_{preset.value}.epub"

        report = process_epub(in_epub, out_epub, opts)
        assert report.success is True, f"{device}/{preset}: {report.error_message}"
        assert report.error_code is ErrorCode.OK
        assert report.stats.toc_status in {"synced", "rebuilt"}
        assert report.stats.chapters_split >= 1
        assert report.stats.fonts_removed >= 1
        assert report.stats.scripts_media_removed >= 1
        if opts.dom.linearize_tables:
            assert report.stats.tables_linearized >= 1
        assert report.stats.footnotes_normalized >= 1
        if opts.images.mode is ImageMode.STRIP_ALL:
            assert report.stats.images_stripped >= 5
        else:
            assert report.stats.orphan_images_removed >= 2
        assert report.stats.text_fixes.encoding_fixes >= 1

        out_bytes = out_epub.read_bytes()
        assert_valid_epub_zip(out_bytes, require_stored_media=True)
        opf = assert_opf_manifest_and_spine_valid(out_bytes)
        docs = assert_valid_xhtml_documents(out_bytes)
        toc = assert_toc_targets_resolve(out_bytes)
        assert toc.ncx_targets == toc.nav_targets
        assert any(t.endswith("#sec-35") for t in toc.ncx_targets)

        with zipfile.ZipFile(io.BytesIO(out_bytes), "r") as zf:
            names = set(zf.namelist())
            assert "iTunesMetadata.plist" not in names
            assert "OEBPS/images/unused_orphan.jpg" not in names
            assert "OEBPS/images/css_orphan.jpg" not in names
            assert "OEBPS/fonts/custom.ttf" not in names
            assert "OEBPS/scripts/app.js" not in names
            assert "OEBPS/media/clip.mp3" not in names
            assert "OEBPS/styles/page-template.xpgt" not in names
            assert opf.cover_href is not None and opf.cover_href in names

            # Check multilingual preservation across the three language chapters.
            spine_paths = [opf.manifest_hrefs[idref] for idref in opf.spine_idrefs]
            combined_text = "\n".join("".join(docs[p].itertext()) for p in spine_paths)
            for token in (
                "Perché",
                "caffè",
                "città",
                "l\u2019estate",
                "漢字",
                "かんじ",
                "الفصل الثالث",
                "Sezione 35",
            ):
                assert token in combined_text, f"{device}/{preset}: missing {token!r}"

            cjk_path = next(p for p in spine_paths if "ch02_cjk" in p)
            rtl_path = next(p for p in spine_paths if "ch03_rtl" in p)
            assert_multilingual_text_preserved(
                zf.read(cjk_path),
                ("漢字", "かんじ", "日本語"),
                require_ruby=True,
            )
            assert_multilingual_text_preserved(
                zf.read(rtl_path),
                ("الفصل الثالث",),
                require_rtl_dir=True,
            )

            # Image policy checks per preset.
            if opts.images.mode is ImageMode.STRIP_ALL:
                assert report.stats.images_stripped >= 2
            else:
                if opts.images.light_novel_mode:
                    assert report.stats.images_split >= 1
                    assert "OEBPS/images/spread_part1.jpg" in names
                    assert "OEBPS/images/spread_part2.jpg" in names
                for href in opf.manifest_hrefs.values():
                    if href.lower().endswith((".jpg", ".jpeg")):
                        img_data = zf.read(href)
                        assert_jpeg_is_baseline_sof0(img_data)
                        assert_image_dimensions_within(img_data, profile.width, profile.height)

    # Confirm byte-for-byte determinism on repeated run and immutable input bytes.
    det_a = tmp_path / "det_a.epub"
    det_b = tmp_path / "det_b.epub"
    opts_det = resolve_processing_options(PresetId.LIGHT_NOVEL, DeviceId.X4)
    assert process_epub(in_epub, det_a, opts_det).success is True
    assert process_epub(in_epub, det_b, opts_det).success is True
    assert det_a.read_bytes() == det_b.read_bytes()
    assert in_epub.read_bytes() == omnibus_bytes
    assert not list(tmp_path.glob(".epubslim-*.tmp"))


def _make_textured_jpeg_bytes(width: int, height: int, *, quality: int = 95) -> bytes:
    """Create a deterministic high-entropy progressive JPEG (~100s KB) for realistic stress."""
    raw = bytearray(width * height * 3)
    for y in range(0, height, 4):
        row_base = y * width * 3
        for x in range(0, width, 4):
            r = (x * 7 + y * 13) & 0xFF
            g = (x * 11 ^ y * 17) & 0xFF
            b = ((x + y) * 19) & 0xFF
            for dy in range(min(4, height - y)):
                base = row_base + dy * width * 3 + x * 3
                for dx in range(min(4, width - x)):
                    idx = base + dx * 3
                    raw[idx] = r
                    raw[idx + 1] = g
                    raw[idx + 2] = b
    img = Image.frombytes("RGB", (width, height), bytes(raw))
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=quality, progressive=True)
    return buf.getvalue()


@pytest.mark.stress
def test_stress_large_images_and_modes(tmp_path: Path) -> None:
    """Stress high-resolution images across all ImageMode options and verify invariants."""
    hi_photo = _make_textured_jpeg_bytes(2400, 3200, quality=95)
    hi_spread = make_spread_jpeg_bytes(3000, 2000, quality=95)
    hi_png = make_png_bytes(1600, 1200, mode="RGB", color=(180, 180, 180))

    epub_bytes = build_epub_bytes(
        EpubSpec(
            version="3.0",
            title="High Res Media Stress",
            author="Photo Stress",
            language="en",
            chapters=(
                ChapterSpec(
                    href="text/gallery.xhtml",
                    title="Gallery",
                    body_xhtml=(
                        "<h1>Gallery</h1>"
                        '<p><img src="../images/hi_photo.jpg" alt="Photo"/></p>'
                        '<p><img src="../images/hi_spread.jpg" alt="Spread"/></p>'
                        '<p><img src="../images/hi_png.png" alt="PNG"/></p>'
                    ),
                ),
            ),
            assets=(
                AssetSpec(
                    href="images/hi_photo.jpg",
                    data=hi_photo,
                    media_type="image/jpeg",
                    id="img-1",
                ),
                AssetSpec(
                    href="images/hi_spread.jpg",
                    data=hi_spread,
                    media_type="image/jpeg",
                    id="img-2",
                ),
                AssetSpec(
                    href="images/hi_png.png",
                    data=hi_png,
                    media_type="image/png",
                    id="img-3",
                ),
            ),
        )
    )
    in_epub = tmp_path / "large_images.epub"
    in_epub.write_bytes(epub_bytes)
    profile = get_device_profile(DeviceId.X4_CLASSIC)

    for mode in ImageMode:
        out_epub = tmp_path / f"out_{mode.value}.epub"
        opts = ProcessingOptions(
            device=DeviceId.X4_CLASSIC,
            preset=PresetId.CUSTOM,
            images=ImageOptions(
                mode=mode,
                light_novel_mode=(mode is ImageMode.GRAYSCALE_JPEG),
            ),
            structure=StructureOptions(split_large_chapters=False),
        )
        report = process_epub(in_epub, out_epub, opts)
        assert report.success is True, f"{mode}: {report.error_message}"
        out_bytes = out_epub.read_bytes()
        assert_valid_epub_zip(out_bytes, require_stored_media=True)
        opf = assert_opf_manifest_and_spine_valid(out_bytes)
        assert_valid_xhtml_documents(out_bytes)

        with zipfile.ZipFile(io.BytesIO(out_bytes), "r") as zf:
            if mode is ImageMode.STRIP_ALL:
                assert report.stats.images_stripped == 3
                assert len(out_bytes) < len(epub_bytes)
            else:
                for href in opf.manifest_hrefs.values():
                    lower = href.lower()
                    if lower.endswith((".jpg", ".jpeg")):
                        data = zf.read(href)
                        assert_jpeg_is_baseline_sof0(data)
                        assert_image_dimensions_within(data, profile.width, profile.height)
                    elif lower.endswith(".png"):
                        data = zf.read(href)
                        assert_image_dimensions_within(data, profile.width, profile.height)
                        with Image.open(io.BytesIO(data)) as img:
                            assert img.format == "PNG"


def test_e2e_cancellation_cleanup_batch_and_subprocess(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify cancellation leaves zero partial outputs, zero temp dirs, and intact inputs."""
    # 1. Multi-book batch cancellation: book 1 commits cleanly, book 2 cancels cleanly.
    scratch_batch = tmp_path / "scratch_batch"
    scratch_batch.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(scratch_batch))

    in1 = tmp_path / "book1.epub"
    in2 = tmp_path / "book2.epub"
    raw1 = build_minimal_epub3()
    raw2 = build_oversized_chapter_epub(target_kb=160)
    in1.write_bytes(raw1)
    in2.write_bytes(raw2)

    out_dir = tmp_path / "batch_out"
    out_dir.mkdir()

    discovered = discover_inputs([in1, in2])
    preflight = prepare_batch_plan(
        discovered,
        ProcessingOptions(),
        output_dir=out_dir,
        policy=ConflictPolicy.FAIL,
    )
    planned_out1 = Path(preflight.plan.entries[0].planned_output_path)
    planned_out2 = Path(preflight.plan.entries[1].planned_output_path)

    def _cancel_on_second_book(input_path_str: str, ev: ProgressEvent) -> None:
        if Path(input_path_str).resolve() == in2.resolve() and ev.step_id == "split_chapters":
            raise KeyboardInterrupt("user cancelled book 2")

    with pytest.raises(KeyboardInterrupt):
        run_batch(
            preflight,
            ProcessingOptions(),
            jobs=1,
            progress_callback=_cancel_on_second_book,
        )

    assert planned_out1.is_file()
    assert_valid_epub_zip(planned_out1.read_bytes(), require_stored_media=True)
    assert not planned_out2.exists()
    assert not list(out_dir.glob(".epubslim-*.tmp"))
    assert not list(scratch_batch.glob("epubslim-work-*"))
    assert in1.read_bytes() == raw1
    assert in2.read_bytes() == raw2

    # 2. Real isolated CLI subprocess raising OS SIGINT mid-pipeline -> exit 130 + zero artifacts.
    scratch_sub = tmp_path / "scratch_sub"
    scratch_sub.mkdir()
    sub_out = tmp_path / "sub_out.epub"
    child_code = (
        "import signal, sys\n"
        "from epubslim.cli.__main__ import main\n"
        "from epubslim.engine import batch as batch_mod, pipeline as pipeline_mod\n"
        "real_process = pipeline_mod.process_epub\n"
        "def _sigint_process(inp, outp, opts=None, progress_callback=None, **kw):\n"
        "    def _cb(ev):\n"
        "        if progress_callback is not None:\n"
        "            progress_callback(ev)\n"
        "        if ev.step_id == 'package':\n"
        "            signal.raise_signal(signal.SIGINT)\n"
        "    return real_process(inp, outp, opts, progress_callback=_cb, **kw)\n"
        "batch_mod.process_epub = _sigint_process\n"
        "raise SystemExit(main(['optimize', sys.argv[1], '--output', sys.argv[2]]))\n"
    )
    env = dict(os.environ)
    env["PYTHONUTF8"] = "1"
    env["TMP"] = str(scratch_sub)
    env["TEMP"] = str(scratch_sub)
    env["TMPDIR"] = str(scratch_sub)

    proc = subprocess.run(
        [sys.executable, "-c", child_code, str(in2), str(sub_out)],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
        check=False,
    )
    assert proc.returncode == 130, f"Expected exit 130, got {proc.returncode}:\n{proc.stderr}"
    assert not sub_out.exists()
    assert not list(tmp_path.glob(".epubslim-*.tmp"))
    assert not list(scratch_sub.glob("epubslim-work-*"))
    assert in2.read_bytes() == raw2


class _SubpathStaticHandler(http.server.SimpleHTTPRequestHandler):
    """Serve dist/ both at root '/' and under '/epubslim/' to emulate CF Pages & GH Pages."""

    prefix = "/epubslim"

    def translate_path(self, path: str) -> str:
        parsed = urllib.parse.urlsplit(path).path
        if parsed == self.prefix:
            parsed = "/"
        elif parsed.startswith(f"{self.prefix}/"):
            parsed = parsed[len(self.prefix) :]
        return super().translate_path(parsed)

    def log_message(self, format: str, *args: Any) -> None:
        return


def test_e2e_static_dist_deploy_readiness_gh_pages_and_cf_pages(tmp_path: Path) -> None:
    """Verify dist/ deploy readiness for GitHub Pages (root & subpath) and Cloudflare Pages."""
    dist_dir = tmp_path / "dist"
    proc = subprocess.run(
        [sys.executable, str(BUILD_WEB_SCRIPT), "--output-dir", str(dist_dir)],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"build_web.py failed:\n{proc.stdout}\n{proc.stderr}"

    # 1. Clean-room check: dist/ contains only static web assets and Pyodide runtime modules.
    allowed_top_level = {"index.html", "favicon.ico", "static", "py", "_headers", ".nojekyll"}
    forbidden_parts = {
        "docs",
        "tests",
        "testkit",
        "cli",
        "batch.py",
        "__main__.py",
        "__pycache__",
        ".git",
        ".venv",
    }
    all_dist_files = [p for p in dist_dir.rglob("*") if p.is_file()]
    assert all_dist_files, "dist/ output is unexpectedly empty"
    for file_path in all_dist_files:
        rel_parts = file_path.relative_to(dist_dir).parts
        assert rel_parts[0] in allowed_top_level, (
            f"Unexpected top-level entry in dist/: {file_path}"
        )
        assert not (set(rel_parts) & forbidden_parts), (
            f"Forbidden file leaked into dist/: {file_path}"
        )
        assert file_path.suffix not in {".pyc", ".pyo"}, f"Bytecode leaked into dist/: {file_path}"

    # 2. GitHub Pages (.nojekyll + strictly relative local asset URLs for subpath compatibility).
    nojekyll = dist_dir / ".nojekyll"
    assert nojekyll.is_file()
    assert nojekyll.read_bytes() == b""

    index_html = (dist_dir / "index.html").read_text(encoding="utf-8")
    app_js = (dist_dir / "static" / "app.js").read_text(encoding="utf-8")
    worker_js = (dist_dir / "static" / "worker.js").read_text(encoding="utf-8")

    local_refs = re.findall(r'(?:src|href)="([^"]+)"', index_html)
    assert local_refs, "Expected static asset references in index.html"
    for ref in local_refs:
        if ref.startswith(("http://", "https://", "#", "mailto:")):
            continue
        assert not ref.startswith("/"), f"Root-relative URL breaks GitHub Pages subpath: {ref!r}"
        assert (dist_dir / ref).is_file(), f"Missing asset referenced by index.html: {ref!r}"

    worker_match = re.search(r'new Worker\("([^"]+)"\)', app_js)
    assert worker_match is not None
    worker_ref = worker_match.group(1)
    assert not worker_ref.startswith("/"), f"Worker URL must be relative: {worker_ref!r}"
    assert (dist_dir / worker_ref).is_file()

    for const_name in ("VENDORED_CSSUTILS_WHEEL", "PY_MANIFEST_PATH", "PY_ROOT_PREFIX"):
        const_match = re.search(rf'{const_name}\s*=\s*"([^"]+)"', worker_js)
        assert const_match is not None, f"Missing {const_name} in static/worker.js"
        assert not const_match.group(1).startswith("/"), (
            f"{const_name} must be relative for subpath hosting: {const_match.group(1)!r}"
        )

    # 3. Cloudflare Pages (_headers grammar: path rule followed by indented Header: value lines).
    headers_path = dist_dir / "_headers"
    assert headers_path.is_file()
    header_lines = [
        line
        for line in headers_path.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    ]
    assert header_lines, "dist/_headers must define at least one caching rule"
    saw_path_rule = False
    saw_header_value = False
    for line in header_lines:
        if line.startswith((" ", "\t")):
            assert saw_path_rule, f"Header line before any path rule in _headers: {line!r}"
            assert ":" in line, f"Malformed header line in _headers: {line!r}"
            saw_header_value = True
        else:
            assert line.startswith("/"), f"Invalid path rule in _headers: {line!r}"
            saw_path_rule = True
    assert saw_path_rule and saw_header_value
    assert any(line.lstrip().startswith("Content-Security-Policy:") for line in header_lines), (
        "Expected Content-Security-Policy directive in dist/_headers"
    )

    # 4. Serve dist/ over local HTTP at '/' (CF Pages) and '/epubslim/' (GH Pages).
    handler_cls = functools.partial(_SubpathStaticHandler, directory=str(dist_dir))
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler_cls)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        for base_prefix in ("", "/epubslim"):
            base_url = f"http://127.0.0.1:{port}{base_prefix}/"

            with urllib.request.urlopen(base_url, timeout=5) as resp:
                assert resp.status == 200
                body = resp.read().decode("utf-8")
                assert "./static/app.js" in body
                assert "./static/style.css" in body
                assert "./static/favicon.svg" in body
                assert "./static/favicon.ico" in body

            for fav_rel in ("favicon.ico", "./static/favicon.ico"):
                fav_url = urllib.parse.urljoin(base_url, fav_rel)
                with urllib.request.urlopen(fav_url, timeout=5) as resp:
                    assert resp.status == 200
                    fav_bytes = resp.read()
                    assert fav_bytes.startswith(b"\x00\x00\x01\x00")
                    assert b"<!doctype html>" not in fav_bytes.lower()

            svg_fav_url = urllib.parse.urljoin(base_url, "./static/favicon.svg")
            with urllib.request.urlopen(svg_fav_url, timeout=5) as resp:
                assert resp.status == 200
                svg_bytes = resp.read()
                assert svg_bytes.lstrip().startswith(b"<svg")

            worker_url = urllib.parse.urljoin(base_url, worker_ref)
            with urllib.request.urlopen(worker_url, timeout=5) as resp:
                assert resp.status == 200
                assert b"PYODIDE_VERSION" in resp.read()

            # Resolve wheel, manifest, and every Python module exactly as static/worker.js does.
            wheel_url = urllib.parse.urljoin(
                worker_url, "./wheels/cssutils-2.11.1-py3-none-any.whl"
            )
            with urllib.request.urlopen(wheel_url, timeout=5) as resp:
                assert resp.status == 200
                wheel_bytes = resp.read()
                with zipfile.ZipFile(io.BytesIO(wheel_bytes), "r") as zf:
                    assert any(name.endswith(".py") for name in zf.namelist())

            manifest_url = urllib.parse.urljoin(worker_url, "../py/manifest.json")
            with urllib.request.urlopen(manifest_url, timeout=5) as resp:
                assert resp.status == 200
                manifest_entries = json.loads(resp.read().decode("utf-8"))
            assert manifest_entries == sorted(manifest_entries)
            assert "epubslim/web/api.py" in manifest_entries

            for rel_entry in manifest_entries:
                mod_url = urllib.parse.urljoin(worker_url, f"../py/{rel_entry}")
                with urllib.request.urlopen(mod_url, timeout=5) as resp:
                    assert resp.status == 200
                    assert resp.read(), f"Empty Python module served at {mod_url}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)

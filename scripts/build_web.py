"""Cross-platform stdlib builder for the static Pyodide web bundle in dist/.

Copies index.html, static/, and Pyodide-safe src/epubslim/ runtime modules
(strictly excluding cli/, tests/, __pycache__/, __main__.py, and engine/batch.py)
into dist/py/epubslim/, and writes sorted POSIX dist/py/manifest.json,
dist/_headers, and dist/.nojekyll for Cloudflare Pages and GitHub Pages
compatibility.

When optional deployment settings (--site-url / EPUBSLIM_SITE_URL,
--google-site-verification / EPUBSLIM_GOOGLE_SITE_VERIFICATION, and/or
--github-url / EPUBSLIM_GITHUB_URL) are provided, build_web.py injects
SEO/verification metadata and/or the footer GitHub link into dist/index.html
and emits dist/robots.txt and dist/sitemap.xml while keeping repository sources
and local builds completely clean and host-agnostic.
"""

from __future__ import annotations

import argparse
import html
import json
import os
import re
import shutil
from pathlib import Path
from urllib.parse import urlsplit
from xml.sax.saxutils import escape as xml_escape

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_OUTPUT_DIR = REPO_ROOT / "dist"
SITE_NAME = "epubslim"
ENV_SITE_URL = "EPUBSLIM_SITE_URL"
ENV_GOOGLE_SITE_VERIFICATION = "EPUBSLIM_GOOGLE_SITE_VERIFICATION"
ENV_GITHUB_URL = "EPUBSLIM_GITHUB_URL"

EXCLUDED_DIR_NAMES: frozenset[str] = frozenset({"cli", "tests", "__pycache__"})
EXCLUDED_REL_FILES: frozenset[str] = frozenset({"__main__.py", "engine/batch.py"})
EXCLUDED_SUFFIXES: frozenset[str] = frozenset({".pyc", ".pyo"})

CSP_POLICY = (
    "default-src 'self'; "
    "script-src 'self' https://cdn.jsdelivr.net 'wasm-unsafe-eval'; "
    "connect-src 'self' https://cdn.jsdelivr.net; "
    "worker-src 'self'; "
    "img-src 'self' data: blob:; "
    "style-src 'self'; "
    "font-src 'self'; "
    "object-src 'none'; "
    "base-uri 'none'; "
    "form-action 'none'; "
    "frame-ancestors 'none'"
)

HEADERS_CONTENT = (
    "/*\n"
    "  X-Content-Type-Options: nosniff\n"
    "  Referrer-Policy: no-referrer\n"
    f"  Content-Security-Policy: {CSP_POLICY}\n"
    "/py/*\n"
    "  Cache-Control: public, max-age=300\n"
    "/static/*\n"
    "  Cache-Control: public, max-age=300\n"
)


def _should_include_py_module(rel_posix: str) -> bool:
    parts = rel_posix.split("/")
    if any(part in EXCLUDED_DIR_NAMES for part in parts):
        return False
    if rel_posix in EXCLUDED_REL_FILES:
        return False
    if any(rel_posix.endswith(suffix) for suffix in EXCLUDED_SUFFIXES):
        return False
    return rel_posix.endswith(".py")


def _normalize_site_url(site_url: str | None) -> str | None:
    if site_url is None:
        return None
    cleaned = site_url.strip().rstrip("/")
    if not cleaned:
        return None
    if any(ch in cleaned for ch in ("\r", "\n")):
        raise ValueError("site_url must not contain newlines")
    if not cleaned.startswith(("https://", "http://")):
        raise ValueError(f"site_url must start with http:// or https://, got {site_url!r}")
    return cleaned


def _normalize_github_url(github_url: str | None) -> str | None:
    if github_url is None:
        return None
    cleaned = github_url.strip()
    if not cleaned:
        return None
    if any(ch in cleaned for ch in ("\r", "\n")):
        raise ValueError("github_url must not contain newlines")
    if not cleaned.startswith(("https://", "http://")):
        raise ValueError(f"github_url must start with http:// or https://, got {github_url!r}")
    return cleaned


def _normalize_verification_token(token: str | None) -> str | None:
    if token is None:
        return None
    cleaned = token.strip()
    if not cleaned:
        return None
    if any(ch in cleaned for ch in ("\r", "\n")):
        raise ValueError("google_site_verification token must not contain newlines")
    return cleaned


def _format_json_ld_block(payload: dict[str, object]) -> list[str]:
    ld_json = json.dumps(payload, indent=2).replace("</", "<\\/")
    indented_ld = "\n".join(f"      {line}" for line in ld_json.splitlines())
    return [
        '    <script type="application/ld+json">',
        indented_ld,
        "    </script>",
    ]


def _build_head_injection(
    site_url: str | None,
    google_site_verification: str | None,
) -> str:
    snippets: list[str] = []
    if google_site_verification is not None:
        escaped_token = html.escape(google_site_verification, quote=True)
        snippets.append(f'    <meta name="google-site-verification" content="{escaped_token}" />')
    if site_url is not None:
        canonical = f"{site_url}/"
        escaped_canonical = html.escape(canonical, quote=True)
        hostname = urlsplit(canonical).hostname
        website_ld_payload: dict[str, object] = {
            "@context": "https://schema.org",
            "@type": "WebSite",
            "name": SITE_NAME,
            "url": canonical,
        }
        if hostname:
            website_ld_payload["alternateName"] = hostname
        webapp_ld_payload: dict[str, object] = {
            "@context": "https://schema.org",
            "@type": "WebApplication",
            "name": SITE_NAME,
            "url": canonical,
            "applicationCategory": "UtilitiesApplication",
            "operatingSystem": "Any",
            "description": (
                "100% client-side EPUB optimizer for pocket e-ink readers "
                "(Xteink X4 Classic, X4, X3) running locally in the browser with zero uploads."
            ),
            "offers": {
                "@type": "Offer",
                "price": "0",
                "priceCurrency": "USD",
            },
        }
        snippets.extend(
            [
                f'    <link rel="canonical" href="{escaped_canonical}" />',
                f'    <meta property="og:site_name" content="{SITE_NAME}" />',
                '    <meta property="og:type" content="website" />',
                '    <meta property="og:title" content="epubslim — Local EPUB Optimizer" />',
                '    <meta property="og:description" content="100% client-side EPUB optimizer '
                "for pocket e-ink readers (Xteink X4 Classic, X4, X3). Zero uploads, runs "
                'locally in your browser." />',
                f'    <meta property="og:url" content="{escaped_canonical}" />',
                '    <meta name="twitter:card" content="summary" />',
                '    <meta name="twitter:title" content="epubslim — Local EPUB Optimizer" />',
                '    <meta name="twitter:description" content="100% client-side EPUB optimizer '
                'for pocket e-ink readers (Xteink X4 Classic, X4, X3). Zero uploads." />',
                *_format_json_ld_block(website_ld_payload),
                *_format_json_ld_block(webapp_ld_payload),
            ]
        )
    return "\n".join(snippets)


def _build_footer_github_injection(github_url: str | None) -> str:
    if github_url is None:
        return ""
    escaped_url = html.escape(github_url, quote=True)
    return (
        '        <span class="footer-sep" aria-hidden="true">·</span>\n'
        f'        <a class="footer-link" href="{escaped_url}" '
        'target="_blank" rel="noopener noreferrer">GitHub</a>'
    )


def _write_index_html(
    src_path: Path,
    dst_path: Path,
    site_url: str | None,
    google_site_verification: str | None,
    github_url: str | None = None,
) -> None:
    head_injection = _build_head_injection(site_url, google_site_verification)
    footer_injection = _build_footer_github_injection(github_url)
    if not head_injection and not footer_injection:
        shutil.copy2(src_path, dst_path)
        return
    html_text = src_path.read_text(encoding="utf-8")
    if head_injection:
        closing_head = "  </head>"
        if closing_head not in html_text:
            raise ValueError(f"Expected {closing_head!r} marker in {src_path}")
        html_text = html_text.replace(closing_head, f"{head_injection}\n{closing_head}", 1)
    if footer_injection:
        footer_line_match = re.search(
            r'(<p\s+class="footer-line">.*?)(      </p>)',
            html_text,
            flags=re.DOTALL,
        )
        if footer_line_match is None:
            raise ValueError(f"Expected .footer-line block in {src_path}")
        insert_at = footer_line_match.start(2)
        html_text = html_text[:insert_at] + f"{footer_injection}\n" + html_text[insert_at:]
    dst_path.write_text(html_text, encoding="utf-8")


def _build_robots_txt(site_url: str) -> str:
    return f"User-agent: *\nAllow: /\nDisallow: /py/\n\nSitemap: {site_url}/sitemap.xml\n"


def _build_sitemap_xml(site_url: str) -> str:
    loc = xml_escape(f"{site_url}/")
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
        "  <url>\n"
        f"    <loc>{loc}</loc>\n"
        "  </url>\n"
        "</urlset>\n"
    )


def build_web_bundle(
    output_dir: Path | None = None,
    repo_root: Path | None = None,
    site_url: str | None = None,
    google_site_verification: str | None = None,
    github_url: str | None = None,
) -> list[str]:
    """Assemble the static web bundle and return the sorted manifest entries."""
    root = (repo_root or REPO_ROOT).resolve()
    dist_dir = (output_dir or (root / "dist")).resolve()
    normalized_site_url = _normalize_site_url(site_url)
    normalized_verification = _normalize_verification_token(google_site_verification)
    normalized_github_url = _normalize_github_url(github_url)

    index_src = root / "index.html"
    static_src = root / "static"
    favicon_src = static_src / "favicon.ico"
    pkg_src = root / "src" / "epubslim"

    if not index_src.is_file():
        raise FileNotFoundError(f"Missing index.html at {index_src}")
    if not static_src.is_dir():
        raise FileNotFoundError(f"Missing static/ directory at {static_src}")
    if not favicon_src.is_file():
        raise FileNotFoundError(f"Missing favicon.ico at {favicon_src}")
    if not pkg_src.is_dir():
        raise FileNotFoundError(f"Missing src/epubslim/ package at {pkg_src}")

    if dist_dir.exists():
        shutil.rmtree(dist_dir)
    dist_dir.mkdir(parents=True, exist_ok=True)

    _write_index_html(
        index_src,
        dist_dir / "index.html",
        site_url=normalized_site_url,
        google_site_verification=normalized_verification,
        github_url=normalized_github_url,
    )
    shutil.copytree(
        static_src,
        dist_dir / "static",
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "*.pyo"),
    )
    shutil.copy2(favicon_src, dist_dir / "favicon.ico")

    py_root = dist_dir / "py"
    pkg_dst = py_root / "epubslim"
    pkg_dst.mkdir(parents=True, exist_ok=True)

    manifest_entries: list[str] = []
    for src_file in sorted(pkg_src.rglob("*.py")):
        if not src_file.is_file():
            continue
        rel_in_pkg = src_file.relative_to(pkg_src).as_posix()
        if not _should_include_py_module(rel_in_pkg):
            continue
        dst_file = pkg_dst / Path(*rel_in_pkg.split("/"))
        dst_file.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src_file, dst_file)
        manifest_entries.append(f"epubslim/{rel_in_pkg}")

    manifest_entries.sort()
    manifest_path = py_root / "manifest.json"
    manifest_path.write_text(
        json.dumps(manifest_entries, indent=2) + "\n",
        encoding="utf-8",
    )

    (dist_dir / "_headers").write_text(HEADERS_CONTENT, encoding="utf-8")
    (dist_dir / ".nojekyll").write_text("", encoding="utf-8")
    if normalized_site_url is not None:
        (dist_dir / "robots.txt").write_text(
            _build_robots_txt(normalized_site_url),
            encoding="utf-8",
        )
        (dist_dir / "sitemap.xml").write_text(
            _build_sitemap_xml(normalized_site_url),
            encoding="utf-8",
        )

    return manifest_entries


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="build_web.py",
        description="Build the static Pyodide web bundle for epubslim.",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=DEFAULT_OUTPUT_DIR,
        help="Target output directory for the static bundle (default: ./dist).",
    )
    parser.add_argument(
        "--site-url",
        default=None,
        help=(
            "Optional canonical public site URL to inject SEO metadata and emit "
            f"robots.txt/sitemap.xml (falls back to {ENV_SITE_URL})."
        ),
    )
    parser.add_argument(
        "--google-site-verification",
        default=None,
        help=(
            "Optional Google Search Console verification token to inject into "
            f"dist/index.html (falls back to {ENV_GOOGLE_SITE_VERIFICATION})."
        ),
    )
    parser.add_argument(
        "--github-url",
        default=None,
        help=(
            "Optional GitHub repository/profile URL to inject as a footer link in "
            f"dist/index.html (falls back to {ENV_GITHUB_URL})."
        ),
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    site_url = args.site_url if args.site_url is not None else os.environ.get(ENV_SITE_URL)
    google_verification = (
        args.google_site_verification
        if args.google_site_verification is not None
        else os.environ.get(ENV_GOOGLE_SITE_VERIFICATION)
    )
    github_url = args.github_url if args.github_url is not None else os.environ.get(ENV_GITHUB_URL)
    entries = build_web_bundle(
        output_dir=args.output_dir,
        site_url=site_url,
        google_site_verification=google_verification,
        github_url=github_url,
    )
    print(f"Built web bundle in {args.output_dir} ({len(entries)} Python modules).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

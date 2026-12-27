"""Cross-platform mechanical verification runner for epubslim.

Tiers:
    --fast      : ruff check, ruff format --check, mypy src/, pure unit tests
    (default)   : --fast + E2E suite + static web bundle build check
    --full      : lint/typecheck + web bundle build + preset/device matrix + single-pass full suite
    --security  : static boundary/XXE/zip-slip audit + runtime dependency/license + pip-audit

The --agent flag is composable with every tier: it prints one concise
[PASS]/[FAIL] line per step and emits full stdout/stderr only on failure.
"""

from __future__ import annotations

import argparse
import ast
import os
import re
import subprocess
import sys
import time
import tomllib
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC_DIR = ROOT / "src" / "epubslim"
CORE_DIR = SRC_DIR / "core"
WEB_DIR = SRC_DIR / "web"
TESTS_DIR = ROOT / "tests"
UNIT_TESTS_DIR = TESTS_DIR / "unit"
E2E_TESTS_DIR = TESTS_DIR / "e2e"
BUILD_WEB_SCRIPT = ROOT / "scripts" / "build_web.py"
PYPROJECT_PATH = ROOT / "pyproject.toml"

ALLOWED_RUNTIME_DEPS: frozenset[str] = frozenset({"pillow", "lxml", "cssutils"})

FORBIDDEN_CORE_IMPORTS: frozenset[str] = frozenset(
    {
        "os",
        "pathlib",
        "subprocess",
        "multiprocessing",
        "concurrent",
        "socket",
        "http",
        "urllib",
        "shutil",
        "tempfile",
        "signal",
        "epubslim.engine",
        "epubslim.cli",
        "epubslim.web",
    }
)

FORBIDDEN_WEB_IMPORTS: frozenset[str] = frozenset(
    {
        "epubslim.cli",
        "epubslim.engine.batch",
        "multiprocessing",
    }
)

# Narrowly scoped pip-audit ignores for upstream CVEs without a published PyPI fix yet,
# paired with static AST guards guaranteeing the vulnerable module is unreachable in src/.
# Remove CVE-2026-137940 once Pillow >= 13.1.0 is published on PyPI and pinned in pyproject.toml.
UNPATCHED_UPSTREAM_IGNORED_VULNS: tuple[tuple[str, str], ...] = (
    (
        "CVE-2026-137940",
        "Pillow <=13.0.0 ImageMath DoS (13.1.0 unreleased on PyPI; PIL.ImageMath banned in src/)",
    ),
)


@dataclass(frozen=True)
class StepResult:
    name: str
    passed: bool
    duration_s: float
    output: str = ""
    note: str = ""


@dataclass(frozen=True)
class PlannedStep:
    name: str
    cmd: list[str] | None = None
    fn: Callable[[], tuple[bool, str, str]] | None = None
    failure_output: str = ""


def resolve_python() -> str:
    """Prefer the project's local .venv Python when available."""
    candidates = [
        ROOT / ".venv" / "Scripts" / "python.exe",
        ROOT / ".venv" / "bin" / "python",
    ]
    current = Path(sys.executable).resolve()
    for candidate in candidates:
        if candidate.is_file():
            resolved = candidate.resolve()
            if current == resolved:
                return str(current)
            return str(resolved)
    return str(current)


def _run_subprocess_step(name: str, cmd: list[str]) -> StepResult:
    start = time.perf_counter()
    env = dict(os.environ)
    env["PYTHONUTF8"] = "1"
    proc = subprocess.run(
        cmd,
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
        check=False,
    )
    elapsed = time.perf_counter() - start
    combined = ""
    if proc.stdout:
        combined += proc.stdout
    if proc.stderr:
        if combined and not combined.endswith("\n"):
            combined += "\n"
        combined += proc.stderr
    return StepResult(
        name=name,
        passed=proc.returncode == 0,
        duration_s=elapsed,
        output=combined.strip(),
    )


def _run_callable_step(name: str, fn: Callable[[], tuple[bool, str, str]]) -> StepResult:
    start = time.perf_counter()
    passed, output, note = fn()
    elapsed = time.perf_counter() - start
    return StepResult(
        name=name,
        passed=passed,
        duration_s=elapsed,
        output=output.strip(),
        note=note,
    )


def _has_test_files(directory: Path) -> bool:
    return directory.is_dir() and any(directory.rglob("test_*.py"))


def _iter_python_files(directory: Path) -> list[Path]:
    if not directory.is_dir():
        return []
    return sorted(directory.rglob("*.py"))


def _extract_imported_modules(tree: ast.AST) -> list[tuple[int, str]]:
    imports: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imports.append((node.lineno, alias.name))
        elif isinstance(node, ast.ImportFrom) and node.module:
            imports.append((node.lineno, node.module))
    return imports


def _is_forbidden_import(module: str, forbidden: frozenset[str]) -> bool:
    return any(module == item or module.startswith(f"{item}.") for item in forbidden)


def _check_static_security_and_boundaries() -> tuple[bool, str, str]:
    errors: list[str] = []

    for path in _iter_python_files(CORE_DIR):
        rel = path.relative_to(ROOT).as_posix()
        source = path.read_text(encoding="utf-8")
        tree = ast.parse(source, filename=rel)
        for lineno, mod in _extract_imported_modules(tree):
            if _is_forbidden_import(mod, FORBIDDEN_CORE_IMPORTS):
                errors.append(f"{rel}:{lineno}: forbidden import in core layer: {mod!r}")
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Name)
                and node.func.id == "print"
            ):
                errors.append(f"{rel}:{node.lineno}: stdout print() is forbidden in core layer")

    for path in _iter_python_files(WEB_DIR):
        rel = path.relative_to(ROOT).as_posix()
        source = path.read_text(encoding="utf-8")
        tree = ast.parse(source, filename=rel)
        for lineno, mod in _extract_imported_modules(tree):
            if _is_forbidden_import(mod, FORBIDDEN_WEB_IMPORTS):
                errors.append(f"{rel}:{lineno}: forbidden import in web layer: {mod!r}")

    for path in _iter_python_files(SRC_DIR):
        rel = path.relative_to(ROOT).as_posix()
        source = path.read_text(encoding="utf-8")
        tree = ast.parse(source, filename=rel)
        for lineno, mod in _extract_imported_modules(tree):
            if mod == "PIL.ImageMath" or mod.startswith("PIL.ImageMath."):
                errors.append(
                    f"{rel}:{lineno}: PIL.ImageMath is forbidden (mitigates CVE-2026-137940)"
                )
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.ImportFrom)
                and node.module == "PIL"
                and any(alias.name == "ImageMath" for alias in node.names)
            ):
                errors.append(
                    f"{rel}:{node.lineno}: importing ImageMath from PIL is forbidden "
                    "(mitigates CVE-2026-137940)"
                )
            elif isinstance(node, ast.Attribute) and node.attr == "ImageMath":
                errors.append(
                    f"{rel}:{node.lineno}: PIL.ImageMath attribute access is forbidden "
                    "(mitigates CVE-2026-137940)"
                )
            if not isinstance(node, ast.Call):
                continue
            func_name: str | None = None
            if isinstance(node.func, ast.Name):
                func_name = node.func.id
            elif isinstance(node.func, ast.Attribute):
                func_name = node.func.attr

            if func_name == "XMLParser":
                kw_map: dict[str, ast.expr] = {
                    kw.arg: kw.value for kw in node.keywords if kw.arg is not None
                }
                expected = {
                    "resolve_entities": False,
                    "no_network": True,
                    "load_dtd": False,
                }
                for key, expected_val in expected.items():
                    expr = kw_map.get(key)
                    if not (isinstance(expr, ast.Constant) and expr.value is expected_val):
                        errors.append(
                            f"{rel}:{node.lineno}: XMLParser must explicitly set "
                            f"{key}={expected_val!r}"
                        )
            elif func_name == "extractall":
                errors.append(
                    f"{rel}:{node.lineno}: ZipFile.extractall() is forbidden; "
                    "use validated member-by-member extraction"
                )

    if errors:
        return False, "\n".join(errors), ""
    file_count = len(_iter_python_files(SRC_DIR))
    return True, f"Scanned {file_count} source files with zero boundary/XXE violations.", ""


def _check_runtime_deps_and_license() -> tuple[bool, str, str]:
    errors: list[str] = []
    if not PYPROJECT_PATH.is_file():
        return False, "pyproject.toml not found", ""

    data = tomllib.loads(PYPROJECT_PATH.read_text(encoding="utf-8"))
    project = data.get("project", {})

    license_field = project.get("license")
    is_mit = license_field == "MIT" or (
        isinstance(license_field, dict) and license_field.get("text") == "MIT"
    )
    if not is_mit:
        errors.append(f"project.license must be MIT, got {license_field!r}")

    deps = project.get("dependencies", [])
    dep_pattern = re.compile(r"^\s*([A-Za-z0-9_.-]+)")
    parsed_deps: list[str] = []
    for raw_dep in deps:
        match = dep_pattern.match(str(raw_dep))
        if not match:
            errors.append(f"Could not parse runtime dependency: {raw_dep!r}")
            continue
        pkg = match.group(1).lower()
        parsed_deps.append(pkg)
        if pkg not in ALLOWED_RUNTIME_DEPS:
            errors.append(
                f"Unapproved runtime dependency {pkg!r} (allowed Pyodide/MIT set: "
                f"{sorted(ALLOWED_RUNTIME_DEPS)})"
            )

    if errors:
        return False, "\n".join(errors), ""
    return True, f"MIT license & runtime deps verified: {', '.join(parsed_deps)}", ""


def _build_preset_matrix_command(python: str) -> list[str]:
    code = (
        "import json; "
        "from epubslim.core import DeviceId, PresetId, ProcessingOptions, "
        "effective_chapter_max_kb, list_profiles_payload, resolve_processing_options; "
        "payload = json.loads(json.dumps(list_profiles_payload())); "
        "assert len(payload['devices']) == len(DeviceId); "
        "assert len(payload['presets']) == len(PresetId); "
        "[ProcessingOptions.from_dict(json.loads(json.dumps("
        "resolve_processing_options(p, d).to_dict()))) "
        "for d in DeviceId for p in PresetId]; "
        "assert effective_chapter_max_kb(resolve_processing_options()) == 120; "
        "print(f'Verified {len(DeviceId) * len(PresetId)} device x preset combinations.')"
    )
    return [python, "-c", code]


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="verify.py",
        description="Unified mechanical verification runner for epubslim.",
    )
    tier_group = parser.add_mutually_exclusive_group()
    tier_group.add_argument(
        "--fast",
        action="store_true",
        help="Run fast offline checks (ruff lint/format, mypy, pure unit tests).",
    )
    tier_group.add_argument(
        "--full",
        action="store_true",
        help="Run full suite (standard + stress/matrix checks).",
    )
    parser.add_argument(
        "--security",
        action="store_true",
        help="Run security, boundary, license, and dependency vulnerability checks.",
    )
    parser.add_argument(
        "--agent",
        action="store_true",
        help="Concise [PASS]/[FAIL] per-step output; emit full logs only on failure.",
    )
    return parser


def _print_result(result: StepResult, *, agent_mode: bool) -> None:
    status = "PASS" if result.passed else "FAIL"
    suffix = f" — {result.note}" if result.note else ""
    print(f"[{status}] {result.name} ({result.duration_s:.2f}s){suffix}")
    if not result.passed:
        if result.output:
            print(result.output)
    elif not agent_mode and result.output:
        print(result.output)


def plan_steps(args: argparse.Namespace, python: str) -> list[PlannedStep]:
    steps: list[PlannedStep] = []

    run_security_only = args.security and not args.fast and not args.full
    run_fast = not run_security_only
    run_standard = not run_security_only and not args.fast
    run_full = args.full

    if run_fast:
        steps.append(
            PlannedStep(
                name="ruff check",
                cmd=[python, "-m", "ruff", "check", "src", "tests", "scripts"],
            )
        )
        steps.append(
            PlannedStep(
                name="ruff format",
                cmd=[python, "-m", "ruff", "format", "--check", "src", "tests", "scripts"],
            )
        )
        steps.append(PlannedStep(name="mypy src", cmd=[python, "-m", "mypy", "src"]))
        if not run_full:
            steps.append(
                PlannedStep(
                    name="unit tests",
                    cmd=[
                        python,
                        "-m",
                        "pytest",
                        "tests/unit",
                        "-m",
                        "not slow and not stress",
                        "-q",
                    ],
                )
            )

    if run_standard:
        if not run_full:
            if _has_test_files(E2E_TESTS_DIR):
                steps.append(
                    PlannedStep(
                        name="e2e tests",
                        cmd=[
                            python,
                            "-m",
                            "pytest",
                            "tests/e2e",
                            "-m",
                            "not slow and not stress",
                            "-q",
                        ],
                    )
                )
            else:
                steps.append(
                    PlannedStep(
                        name="e2e tests",
                        failure_output=f"No E2E test files found in {E2E_TESTS_DIR}",
                    )
                )
        if BUILD_WEB_SCRIPT.is_file():
            steps.append(PlannedStep(name="web bundle build", cmd=[python, str(BUILD_WEB_SCRIPT)]))
        else:
            steps.append(
                PlannedStep(
                    name="web bundle build",
                    failure_output=f"Web bundle build script not found: {BUILD_WEB_SCRIPT}",
                )
            )

    if run_full:
        steps.append(
            PlannedStep(
                name="preset matrix validation",
                cmd=_build_preset_matrix_command(python),
            )
        )
        if not _has_test_files(UNIT_TESTS_DIR) or not _has_test_files(E2E_TESTS_DIR):
            steps.append(
                PlannedStep(
                    name="full test suite",
                    failure_output=(
                        f"Expected unit and E2E tests under {UNIT_TESTS_DIR} and {E2E_TESTS_DIR}"
                    ),
                )
            )
        else:
            steps.append(
                PlannedStep(name="full test suite", cmd=[python, "-m", "pytest", "tests", "-q"])
            )

    if args.security:
        steps.append(
            PlannedStep(
                name="static security & boundaries",
                fn=_check_static_security_and_boundaries,
            )
        )
        steps.append(
            PlannedStep(
                name="runtime deps & MIT license",
                fn=_check_runtime_deps_and_license,
            )
        )
        audit_cmd = [python, "-m", "pip_audit", "--skip-editable", "--progress-spinner", "off"]
        for cve_id, _ in UNPATCHED_UPSTREAM_IGNORED_VULNS:
            audit_cmd.extend(["--ignore-vuln", cve_id])
        steps.append(PlannedStep(name="pip-audit", cmd=audit_cmd))

    return steps


def _execute_step(step: PlannedStep) -> StepResult:
    if step.failure_output:
        return StepResult(
            name=step.name,
            passed=False,
            duration_s=0.0,
            output=step.failure_output,
        )
    if step.cmd is not None:
        return _run_subprocess_step(step.name, step.cmd)
    if step.fn is not None:
        return _run_callable_step(step.name, step.fn)
    return StepResult(
        name=step.name,
        passed=False,
        duration_s=0.0,
        output=f"Misconfigured verification step: {step.name}",
    )


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    python = resolve_python()
    results = [_execute_step(step) for step in plan_steps(args, python)]

    for res in results:
        _print_result(res, agent_mode=args.agent)

    failed = [res for res in results if not res.passed]
    total_time = sum(res.duration_s for res in results)
    if failed:
        print(
            f"\nVerification FAILED ({len(failed)}/{len(results)} step(s) failed, "
            f"{total_time:.2f}s)."
        )
        return 1
    print(f"\nVerification PASSED ({len(results)}/{len(results)} steps, {total_time:.2f}s).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

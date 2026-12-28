"""Pure offline unit tests for epubslim.web.api JSON boundary contracts."""

from __future__ import annotations

import json

import pytest

from epubslim.core.contracts import DeviceId, ErrorCode, PresetId
from epubslim.web.api import (
    MAX_FILE_SIZE,
    inspect_upload,
    list_profiles,
    run_process,
    validate_options,
)

pytestmark = pytest.mark.unit


def test_list_profiles_returns_all_devices_and_presets() -> None:
    payload = list_profiles()
    roundtripped = json.loads(json.dumps(payload))

    assert roundtripped["default_device"] == DeviceId.X4_CLASSIC.value
    assert roundtripped["default_preset"] == PresetId.BALANCED.value
    assert [d["id"] for d in roundtripped["devices"]] == [d.value for d in DeviceId]
    assert [p["id"] for p in roundtripped["presets"]] == [p.value for p in PresetId]
    assert "firmwares" not in roundtripped

    for preset in roundtripped["presets"]:
        assert preset["label"]
        assert preset["description"]
        assert preset["options"]["preset"] == preset["id"]


def test_validate_options_accepts_presets_and_rejects_invalid_payloads() -> None:
    for device in DeviceId:
        for preset in PresetId:
            res = validate_options({"device": device.value, "preset": preset.value})
            assert res == {"valid": True, "error_code": ErrorCode.OK.value, "error": ""}

    # Valid custom nested overrides (including all Web UI option groups)
    custom = validate_options(
        {
            "device": "x3",
            "preset": "custom",
            "images": {"mode": "strip_all", "jpeg_quality": 75, "contrast_factor": 1.3},
            "structure": {"chapter_max_kb": 90, "default_language": "it"},
            "text": {"normalize_quotes": True, "fix_punctuation": True},
            "metadata": {
                "filename_format": "custom",
                "filename_template": "{series} #{series_index} - {title}",
                "edits": {"title": "Edited Title", "author": "Author"},
            },
        }
    )
    assert custom["valid"] is True
    assert custom["error_code"] == ErrorCode.OK.value

    # Invalid cases must return structured INVALID_OPTIONS errors
    invalid_cases = [
        {"device": "unknown_device"},
        {"preset": "nonexistent"},
        {"images": {"jpeg_quality": 20}},
        {"images": {"contrast_factor": 3.5}},
        {"structure": {"chapter_max_kb": 5}},
        {"metadata": {"filename_format": "custom", "filename_template": ""}},
        {"metadata": {"filename_format": "custom", "filename_template": "{unknown_var}"}},
        {"metadata": {"edits": {"invalid_key": "value"}}},
        {"firmware": "stock"},
    ]
    for bad in invalid_cases:
        res = validate_options(bad)
        assert res["valid"] is False, f"Expected failure for {bad}"
        assert res["error_code"] == ErrorCode.INVALID_OPTIONS.value
        assert res["error"]

    non_mapping = validate_options("not-a-dict")  # type: ignore[arg-type]
    assert non_mapping["valid"] is False
    assert non_mapping["error_code"] == ErrorCode.INVALID_OPTIONS.value


def test_inspect_upload_rejects_unsupported_extension_and_oversized_file() -> None:
    bad_ext = inspect_upload("nonexistent.pdf", "manual.pdf", 1024)
    assert bad_ext["error_code"] == ErrorCode.UNSUPPORTED_FORMAT.value
    assert bad_ext["filename"] == "manual.pdf"
    assert bad_ext["is_kepub"] is False

    too_big = inspect_upload("nonexistent.kepub.epub", "giant.kepub.epub", MAX_FILE_SIZE + 1)
    assert too_big["error_code"] == ErrorCode.FILE_TOO_LARGE.value
    assert too_big["is_kepub"] is True
    assert too_big["file_size"] == MAX_FILE_SIZE + 1


def test_run_process_rejects_invalid_options_and_unsupported_filename() -> None:
    bad_ext = run_process(
        input_path="in.pdf",
        output_path="out.epub",
        filename="book.pdf",
        params={"device": "x4_classic", "preset": "balanced"},
    )
    assert bad_ext["success"] is False
    assert bad_ext["error_code"] == ErrorCode.UNSUPPORTED_FORMAT.value

    bad_opts = run_process(
        input_path="in.epub",
        output_path="out.epub",
        filename="book.epub",
        params={"metadata": {"filename_format": "custom", "filename_template": ""}},
    )
    assert bad_opts["success"] is False
    assert bad_opts["error_code"] == ErrorCode.INVALID_OPTIONS.value
    assert bad_opts["error_message"]

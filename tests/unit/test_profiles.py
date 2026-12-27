"""Pure offline unit tests for epubslim.core.profiles."""

from __future__ import annotations

import json

import pytest

from epubslim.core.contracts import (
    ContractValidationError,
    DeviceId,
    FirmwareTarget,
    ImageMode,
    PresetId,
    ProcessingOptions,
)
from epubslim.core.profiles import (
    DEVICE_PROFILES,
    effective_chapter_max_kb,
    get_device_profile,
    list_profiles_payload,
    resolve_processing_options,
)


@pytest.mark.unit
def test_device_registry_dimensions_and_thresholds() -> None:
    assert set(DEVICE_PROFILES.keys()) == set(DeviceId)

    x4c = get_device_profile(DeviceId.X4_CLASSIC)
    assert (x4c.width, x4c.height) == (480, 800)
    assert x4c.default_chapter_max_kb == 120
    assert x4c.max_dimension == 1024
    assert x4c.gray_levels == (0, 85, 170, 255)

    x4 = get_device_profile("x4")
    assert (x4.width, x4.height) == (480, 800)
    assert x4.default_chapter_max_kb == 100

    x3 = get_device_profile(DeviceId.X3)
    assert (x3.width, x3.height) == (528, 792)
    assert x3.default_chapter_max_kb == 100


@pytest.mark.unit
def test_preset_matrix_matches_spec() -> None:
    balanced_x4c = resolve_processing_options(PresetId.CROSSPOINT_BALANCED, DeviceId.X4_CLASSIC)
    assert balanced_x4c.firmware is FirmwareTarget.CROSSPOINT
    assert balanced_x4c.images.mode is ImageMode.GRAYSCALE_JPEG
    assert balanced_x4c.images.jpeg_quality == 80
    assert balanced_x4c.images.contrast_factor == 1.25
    assert balanced_x4c.images.skip_small_baseline_jpeg is True
    assert balanced_x4c.structure.chapter_max_kb is None
    assert effective_chapter_max_kb(balanced_x4c) == 120
    assert balanced_x4c.text.normalize_quotes is False
    assert balanced_x4c.text.fix_punctuation is False

    balanced_x4 = resolve_processing_options(PresetId.CROSSPOINT_BALANCED, DeviceId.X4)
    assert effective_chapter_max_kb(balanced_x4) == 100

    stock = resolve_processing_options(PresetId.STOCK_TEXT_ONLY, DeviceId.X4_CLASSIC)
    assert stock.firmware is FirmwareTarget.STOCK
    assert stock.images.mode is ImageMode.STRIP_ALL
    assert stock.structure.chapter_max_kb == 100
    assert effective_chapter_max_kb(stock) == 100
    assert stock.dom.linearize_tables is True

    novel = resolve_processing_options(PresetId.CROSSPOINT_NOVEL, DeviceId.X4_CLASSIC)
    assert novel.firmware is FirmwareTarget.CROSSPOINT
    assert novel.images.mode is ImageMode.INDEXED_PNG_AUTO
    assert novel.images.jpeg_quality == 82
    assert novel.images.contrast_factor == 1.2
    assert effective_chapter_max_kb(novel) == 120

    ln = resolve_processing_options(PresetId.LIGHT_NOVEL, DeviceId.X4_CLASSIC)
    assert ln.firmware is FirmwareTarget.CROSSPOINT
    assert ln.images.mode is ImageMode.GRAYSCALE_JPEG
    assert ln.images.light_novel_mode is True
    assert ln.dom.linearize_tables is False
    assert effective_chapter_max_kb(ln) == 120

    custom = resolve_processing_options(
        PresetId.CUSTOM,
        DeviceId.X3,
        overrides={
            "images": {"mode": "dithered_4level", "jpeg_quality": 90},
            "structure": {"chapter_max_kb": 80},
            "text": {"normalize_quotes": True},
        },
    )
    assert custom.preset is PresetId.CUSTOM
    assert custom.device is DeviceId.X3
    assert custom.images.mode is ImageMode.DITHERED_4LEVEL
    assert custom.images.jpeg_quality == 90
    assert effective_chapter_max_kb(custom) == 80
    assert custom.text.normalize_quotes is True

    with pytest.raises(ContractValidationError, match="unknown field"):
        resolve_processing_options(PresetId.CUSTOM, overrides={"images": {"nonexistent": 1}})


@pytest.mark.unit
def test_list_profiles_payload_is_json_serializable() -> None:
    payload = list_profiles_payload()
    encoded = json.dumps(payload)
    decoded = json.loads(encoded)

    assert decoded["default_device"] == "x4_classic"
    assert decoded["default_firmware"] == "crosspoint"
    assert decoded["default_preset"] == "crosspoint_balanced"
    assert {d["id"] for d in decoded["devices"]} == {d.value for d in DeviceId}
    assert set(decoded["firmwares"]) == {fw.value for fw in FirmwareTarget}
    assert {p["id"] for p in decoded["presets"]} == {p.value for p in PresetId}

    for preset_entry in decoded["presets"]:
        rehydrated = ProcessingOptions.from_dict(preset_entry["options"])
        assert rehydrated.preset.value == preset_entry["id"]

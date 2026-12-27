"""Data-driven device profile registry and firmware preset resolver.

Strictly pure Python (zero disk I/O, subprocesses, or UI dependencies).
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from epubslim.core.contracts import (
    ContractValidationError,
    CssOptions,
    DeviceId,
    DeviceProfile,
    DomOptions,
    FirmwareTarget,
    ImageMode,
    ImageOptions,
    MetadataOptions,
    PresetId,
    ProcessingOptions,
    StructureOptions,
    TextCleanOptions,
)

DEVICE_PROFILES: dict[DeviceId, DeviceProfile] = {
    DeviceId.X4_CLASSIC: DeviceProfile(
        id=DeviceId.X4_CLASSIC,
        label="Xteink X4 Classic",
        width=480,
        height=800,
        max_dimension=1024,
        gray_levels=(0, 85, 170, 255),
        default_chapter_max_kb=120,
        supports_stock_images=False,
    ),
    DeviceId.X4: DeviceProfile(
        id=DeviceId.X4,
        label="Xteink X4",
        width=480,
        height=800,
        max_dimension=1024,
        gray_levels=(0, 85, 170, 255),
        default_chapter_max_kb=100,
        supports_stock_images=False,
    ),
    DeviceId.X3: DeviceProfile(
        id=DeviceId.X3,
        label="Xteink X3",
        width=528,
        height=792,
        max_dimension=1024,
        gray_levels=(0, 85, 170, 255),
        default_chapter_max_kb=100,
        supports_stock_images=False,
    ),
}

PRESET_METADATA: dict[PresetId, dict[str, str]] = {
    PresetId.CROSSPOINT_BALANCED: {
        "label": "CrossPoint Balanced",
        "description": (
            "Default all-rounder for CrossPoint firmware: continuous 8-bit grayscale JPEG, "
            "4.3-inch CSS cleanup, font stripping, and typography-safe text repair."
        ),
    },
    PresetId.STOCK_TEXT_ONLY: {
        "label": "Stock Text-Only",
        "description": (
            "Optimized for Stock Xteink firmware: strips interior images (retains cover), "
            "100 KB chapter chunking, full CSS/DOM/table cleanup."
        ),
    },
    PresetId.CROSSPOINT_NOVEL: {
        "label": "CrossPoint Illustrated Novel",
        "description": (
            "Auto-selects 2-bit indexed PNG for diagrams/line-art and grayscale JPEG for photos."
        ),
    },
    PresetId.LIGHT_NOVEL: {
        "label": "Light Novel / Manga",
        "description": (
            "Enables double-page landscape spread splitting in reading order and preserves tables."
        ),
    },
    PresetId.CUSTOM: {
        "label": "Custom",
        "description": "User-customized processing options starting from CrossPoint Balanced.",
    },
}


def get_device_profile(device: DeviceId | str) -> DeviceProfile:
    """Look up a DeviceProfile by DeviceId or its string value."""
    device_id = device if isinstance(device, DeviceId) else DeviceId(device)
    return DEVICE_PROFILES[device_id]


def effective_chapter_max_kb(options: ProcessingOptions) -> int:
    """Resolve the active chapter split threshold in KB for the given options."""
    if options.structure.chapter_max_kb is not None:
        return options.structure.chapter_max_kb
    return get_device_profile(options.device).default_chapter_max_kb


def _deep_merge(base: dict[str, Any], overrides: Mapping[str, Any]) -> dict[str, Any]:
    merged: dict[str, Any] = dict(base)
    for key, value in overrides.items():
        if not isinstance(key, str):
            raise ContractValidationError("Override keys must be strings")
        existing = merged.get(key)
        if isinstance(existing, dict) and isinstance(value, Mapping):
            merged[key] = _deep_merge(existing, value)
        else:
            merged[key] = value
    return merged


def resolve_processing_options(
    preset: PresetId | str = PresetId.CROSSPOINT_BALANCED,
    device: DeviceId | str = DeviceId.X4_CLASSIC,
    firmware: FirmwareTarget | str | None = None,
    overrides: Mapping[str, Any] | None = None,
) -> ProcessingOptions:
    """Build validated ProcessingOptions for a preset, device, and optional overrides."""
    try:
        preset_id = preset if isinstance(preset, PresetId) else PresetId(preset)
    except ValueError as exc:
        raise ContractValidationError(f"Unknown preset: {preset!r}") from exc

    try:
        device_id = device if isinstance(device, DeviceId) else DeviceId(device)
    except ValueError as exc:
        raise ContractValidationError(f"Unknown device: {device!r}") from exc

    resolved_fw: FirmwareTarget
    if firmware is None:
        resolved_fw = (
            FirmwareTarget.STOCK
            if preset_id is PresetId.STOCK_TEXT_ONLY
            else FirmwareTarget.CROSSPOINT
        )
    else:
        try:
            resolved_fw = (
                firmware if isinstance(firmware, FirmwareTarget) else FirmwareTarget(firmware)
            )
        except ValueError as exc:
            raise ContractValidationError(f"Unknown firmware: {firmware!r}") from exc

    if preset_id is PresetId.STOCK_TEXT_ONLY:
        base = ProcessingOptions(
            device=device_id,
            firmware=resolved_fw,
            preset=preset_id,
            images=ImageOptions(mode=ImageMode.STRIP_ALL),
            css=CssOptions(),
            dom=DomOptions(linearize_tables=True),
            structure=StructureOptions(chapter_max_kb=100),
            text=TextCleanOptions(),
            metadata=MetadataOptions(),
        )
    elif preset_id is PresetId.CROSSPOINT_NOVEL:
        base = ProcessingOptions(
            device=device_id,
            firmware=resolved_fw,
            preset=preset_id,
            images=ImageOptions(
                mode=ImageMode.INDEXED_PNG_AUTO,
                jpeg_quality=82,
                contrast_boost=True,
                contrast_factor=1.2,
            ),
            css=CssOptions(),
            dom=DomOptions(),
            structure=StructureOptions(chapter_max_kb=None),
            text=TextCleanOptions(),
            metadata=MetadataOptions(),
        )
    elif preset_id is PresetId.LIGHT_NOVEL:
        base = ProcessingOptions(
            device=device_id,
            firmware=resolved_fw,
            preset=preset_id,
            images=ImageOptions(
                mode=ImageMode.GRAYSCALE_JPEG,
                light_novel_mode=True,
                light_novel_rotate_left=True,
            ),
            css=CssOptions(),
            dom=DomOptions(linearize_tables=False),
            structure=StructureOptions(chapter_max_kb=None),
            text=TextCleanOptions(),
            metadata=MetadataOptions(),
        )
    else:
        # CROSSPOINT_BALANCED and CUSTOM share the safe CrossPoint Balanced baseline.
        base = ProcessingOptions(
            device=device_id,
            firmware=resolved_fw,
            preset=preset_id,
            images=ImageOptions(
                mode=ImageMode.GRAYSCALE_JPEG,
                jpeg_quality=80,
                contrast_boost=True,
                contrast_factor=1.25,
                skip_small_baseline_jpeg=True,
            ),
            css=CssOptions(),
            dom=DomOptions(),
            structure=StructureOptions(chapter_max_kb=None),
            text=TextCleanOptions(),
            metadata=MetadataOptions(),
        )

    if overrides:
        merged = _deep_merge(base.to_dict(), overrides)
        return ProcessingOptions.from_dict(merged)
    return base


def list_profiles_payload() -> dict[str, Any]:
    """Return a JSON-serializable catalog of devices, firmwares, and resolved presets."""
    presets_payload: list[dict[str, Any]] = []
    for preset_id in PresetId:
        meta = PRESET_METADATA[preset_id]
        resolved = resolve_processing_options(preset=preset_id, device=DeviceId.X4_CLASSIC)
        presets_payload.append(
            {
                "id": preset_id.value,
                "label": meta["label"],
                "description": meta["description"],
                "default_firmware": resolved.firmware.value,
                "options": resolved.to_dict(),
            }
        )

    return {
        "default_device": DeviceId.X4_CLASSIC.value,
        "default_firmware": FirmwareTarget.CROSSPOINT.value,
        "default_preset": PresetId.CROSSPOINT_BALANCED.value,
        "devices": [DEVICE_PROFILES[device_id].to_dict() for device_id in DeviceId],
        "firmwares": [fw.value for fw in FirmwareTarget],
        "presets": presets_payload,
    }


__all__ = [
    "DEVICE_PROFILES",
    "PRESET_METADATA",
    "effective_chapter_max_kb",
    "get_device_profile",
    "list_profiles_payload",
    "resolve_processing_options",
]

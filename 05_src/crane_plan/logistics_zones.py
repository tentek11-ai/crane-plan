"""Canonical Stage 2 logistics zones and legacy compatibility projection."""

from __future__ import annotations

from hashlib import sha256
import json

from .models import (
    LogisticsZone,
    LogisticsZoneKind,
    LogisticsZoneOrigin,
    LogisticsZoneState,
    SiteInput,
)


def _legacy_zone_id(kind: LogisticsZoneKind, polygon, ordinal: int) -> str:
    canonical = json.dumps(
        [[round(float(x), 9), round(float(y), 9)] for x, y in polygon],
        separators=(",", ":"),
    )
    digest = sha256(f"{kind.value}:{ordinal}:{canonical}".encode("utf-8")).hexdigest()[:16].upper()
    return f"LOG-{kind.value}-LEGACY-{digest}"


def canonicalize_legacy_logistics(site: SiteInput) -> list[LogisticsZone]:
    """Return existing canonical zones or deterministically migrate legacy polygons."""
    if site.logistics_zones:
        return list(site.logistics_zones)
    zones: list[LogisticsZone] = []
    if site.unloading_zone:
        zones.append(LogisticsZone(
            _legacy_zone_id(LogisticsZoneKind.UNLOADING, site.unloading_zone, 1),
            LogisticsZoneKind.UNLOADING,
            list(site.unloading_zone),
            origin=LogisticsZoneOrigin.LEGACY,
            state=LogisticsZoneState.VALID,
        ))
    for index, polygon in enumerate(site.storage_zones, start=1):
        zones.append(LogisticsZone(
            _legacy_zone_id(LogisticsZoneKind.STORAGE, polygon, index),
            LogisticsZoneKind.STORAGE,
            list(polygon),
            origin=LogisticsZoneOrigin.LEGACY,
            state=LogisticsZoneState.VALID,
        ))
    return zones


def sync_legacy_logistics(site: SiteInput) -> None:
    """Project canonical zones into fields consumed by legacy reports and UI."""
    unloading = next(
        (zone for zone in site.logistics_zones if zone.kind is LogisticsZoneKind.UNLOADING),
        None,
    )
    site.unloading_zone = list(unloading.polygon) if unloading is not None else []
    site.storage_zones = [
        list(zone.polygon)
        for zone in site.logistics_zones
        if zone.kind is LogisticsZoneKind.STORAGE
    ]


def zone_assignment_label(zone: LogisticsZone) -> str:
    """Human-readable one-based crane assignment used on drawings and forms."""
    return "/".join(f"К{slot}" for slot in zone.assigned_crane_slots)

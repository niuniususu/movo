"""Photon geocoding + OSRM driving-route geometry for the roadbook route map.

Public API (all network failures are reported, never raised):
    geocode_place(name, hint="") -> dict | None
    build_route_geo(names, destination="", *, timeout=8.0) -> dict
    reverse_label(lat, lon) -> str
    ATTRIBUTION

The returned geometry is a list of [lon, lat] pairs (GeoJSON order) thinned to
at most 400 points; legs/total use kilometres and whole minutes.
"""
from __future__ import annotations

import bisect
import copy
import logging
import math
import os
import re
import time
from datetime import datetime, timezone
from typing import Any

try:  # httpx ships in the chat-api image; keep pure helpers importable on a bare host.
    import httpx
except ImportError:  # pragma: no cover - only on hosts without httpx
    httpx = None  # type: ignore[assignment]

logger = logging.getLogger(__name__)

ATTRIBUTION = "路线几何 © OpenStreetMap contributors · OSRM；地名解析：Photon"
SOURCE = "OpenStreetMap / OSRM"

DEFAULT_PHOTON_BASE = "https://photon.komoot.io"
DEFAULT_OSRM_BASE = "https://router.project-osrm.org"
# Fallback geocoder used when the public Photon instance is unreachable (it often is).
DEFAULT_OPEN_METEO_BASE = "https://geocoding-api.open-meteo.com"
DEFAULT_OVERPASS_BASE = "https://overpass-api.de/api/interpreter"
_PHOTON_TIMEOUT_CAP = 3.0
_HEADERS = {"User-Agent": "MOVO-Roadbook/1.0 (OpenStreetMap contributors)"}
_PHOTON_LIMIT = 3
_DEFAULT_TIMEOUT = 8.0
_MAX_GEOMETRY_POINTS = 400
_CACHE_TTL_SECONDS = 6 * 60 * 60
_CACHE_MAX_ENTRIES = 64

_PLACE_OSM_VALUES = frozenset({
    "city",
    "county",
    "town",
    "village",
    "hamlet",
    "municipality",
    "state",
    "region",
    "administrative",
    "city district",
    "county district",
    "locality",
})

# cache key: tuple(names) + (destination,) -> (expires_at_monotonic, payload)
_CACHE: dict[tuple[str, ...], tuple[float, dict[str, Any]]] = {}


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------


def _text(value: Any) -> str:
    return value.strip() if isinstance(value, str) else ""


def _photon_base() -> str:
    return (os.environ.get("MOVO_PHOTON_BASE") or DEFAULT_PHOTON_BASE).rstrip("/")


def _osrm_base() -> str:
    return (os.environ.get("MOVO_OSRM_BASE") or DEFAULT_OSRM_BASE).rstrip("/")


def _open_meteo_base() -> str:
    return (os.environ.get("MOVO_OPEN_METEO_BASE") or DEFAULT_OPEN_METEO_BASE).rstrip("/")


def _overpass_base() -> str:
    return (os.environ.get("MOVO_OVERPASS_BASE") or DEFAULT_OVERPASS_BASE).strip()


def _coerce_timeout(value: Any) -> float:
    try:
        timeout = float(value)
    except (TypeError, ValueError):
        return _DEFAULT_TIMEOUT
    if not math.isfinite(timeout) or timeout <= 0:
        return _DEFAULT_TIMEOUT
    return timeout


def _new_client(timeout: float) -> "httpx.AsyncClient":
    if httpx is None:
        raise RuntimeError("httpx is not installed")
    return httpx.AsyncClient(timeout=timeout, trust_env=False, headers=dict(_HEADERS))


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _unavailable(reason: str, started: float | None = None) -> dict[str, str]:
    if started is not None:
        logger.info(
            "roadbook_geo unavailable reason=%s elapsedMs=%d",
            reason,
            int((time.monotonic() - started) * 1000),
        )
    return {"status": "unavailable", "reason": reason}


def _build_label(props: dict[str, Any]) -> str:
    """Build a readable "country state city/name" label from Photon properties."""
    country = _text(props.get("country"))
    state = _text(props.get("state"))
    city = _text(props.get("city"))
    name = _text(props.get("name"))
    parts: list[str] = []
    for part in (country, state, city or name):
        if part and part not in parts:
            parts.append(part)
    if not parts:
        for key in ("county", "district", "locality"):
            extra = _text(props.get(key))
            if extra:
                parts.append(extra)
                break
    return " ".join(parts)


def _pick_photon_candidate(
    features: Any, name: str, original_name: str | None = None
) -> tuple[tuple[int, int, int], int, dict[str, Any]] | None:
    """Pick the best Photon feature for *name*.

    Priority: countrycode CN first, then an allowed place osm_value, then a
    properties.name equal to / containing the requested name.  A first CN
    result is still usable when nothing matches the name.
    """
    if not isinstance(features, list):
        return None
    target = _text(name).casefold()
    best: tuple[tuple[int, int, int, int], dict[str, Any]] | None = None
    for index, feature in enumerate(features):
        if not isinstance(feature, dict):
            continue
        props = feature.get("properties")
        if not isinstance(props, dict):
            continue
        geometry = feature.get("geometry")
        coords = geometry.get("coordinates") if isinstance(geometry, dict) else None
        if not isinstance(coords, (list, tuple)) or len(coords) < 2:
            continue
        try:
            lon = float(coords[0])
            lat = float(coords[1])
        except (TypeError, ValueError):
            continue
        if not (math.isfinite(lon) and math.isfinite(lat)):
            continue
        if not (-180.0 <= lon <= 180.0 and -90.0 <= lat <= 90.0):
            continue
        osm_value = str(props.get("osm_value") or "")
        is_cn = _text(props.get("countrycode")).upper() == "CN"
        allowed = osm_value in _PLACE_OSM_VALUES
        candidate_name = _text(props.get("name")).casefold()
        matches = bool(
            target
            and candidate_name
            and (candidate_name == target or target in candidate_name or candidate_name in target)
        )
        rank = (0 if is_cn else 1, 0 if allowed else 1, 0 if matches else 1, index)
        if best is None or rank < best[0]:
            best = (
                rank,
                {
                    "name": original_name if isinstance(original_name, str) else name,
                    "lat": lat,
                    "lon": lon,
                    "label": _build_label(props),
                    "osmValue": osm_value,
                },
            )
    if best is None:
        return None
    return best[0][:3], best[0][3], best[1]


def _pick_photon_result(features: Any, name: str, original_name: str | None = None) -> dict[str, Any] | None:
    candidate = _pick_photon_candidate(features, name, original_name=original_name)
    return candidate[2] if candidate is not None else None


# ---------------------------------------------------------------------------
# Photon / OSRM HTTP
# ---------------------------------------------------------------------------


async def _photon_get_json(client: "httpx.AsyncClient", url: str, params: dict[str, Any]) -> dict[str, Any] | None:
    query = dict(params)
    query["lang"] = "zh"
    response = await client.get(url, params=query)
    if response.status_code == 400 and "lang" in (response.text or "").lower():
        # The public Photon instance currently supports default/de/en/fr only.
        # Retry without lang so local (Chinese) names are returned instead of failing.
        query.pop("lang", None)
        response = await client.get(url, params=query)
    if response.status_code != 200:
        logger.info("roadbook_geo photon http status=%s", response.status_code)
        return None
    try:
        payload = response.json()
    except ValueError:
        logger.info("roadbook_geo photon invalid json")
        return None
    return payload if isinstance(payload, dict) else None


async def _geocode_core(
    client: "httpx.AsyncClient",
    base: str,
    name: str,
    hint: str = "",
    *,
    original_name: str | None = None,
) -> dict[str, Any] | None:
    clean = _text(name)
    if not clean:
        return None
    hint_text = _text(hint)
    queries = [clean]
    if hint_text and hint_text.casefold() not in clean.casefold():
        queries.append(f"{clean}, {hint_text}")
    best_key: tuple[int, int, int, int, int] | None = None
    best_result: dict[str, Any] | None = None
    for query_index, query in enumerate(queries[:2]):
        payload = await _photon_get_json(client, f"{base}/api", {"q": query, "limit": _PHOTON_LIMIT})
        if payload is None:
            continue
        candidate = _pick_photon_candidate(payload.get("features"), clean, original_name=original_name)
        if candidate is None:
            continue
        rank, feature_index, result = candidate
        key = rank + (query_index, feature_index)
        if best_key is None or key < best_key:
            best_key = key
            best_result = result
        if rank == (0, 0, 0):
            # A CN place whose name matches cannot be beaten by the hint query.
            break
    return best_result


async def _open_meteo_geocode(
    client: "httpx.AsyncClient",
    base: str,
    name: str,
    hint: str = "",
) -> dict[str, Any] | None:
    """Fallback geocoder (Open-Meteo, free, no key). Good for cities/towns; returns the Photon-like shape."""
    clean = _text(name)
    if len(clean) < 2:
        return None
    # Chinese city names often only resolve with the 市 suffix ("大理" -> a small village in Sichuan,
    # while "大理市" -> the real city in Yunnan), so query both forms and rank the combined results.
    queries = [clean]
    if not clean.endswith("市") and "市" not in clean:
        queries.append(clean + "市")
    all_results: list[dict[str, Any]] = []
    for query_text in queries:
        try:
            response = await client.get(
                f"{base}/v1/search",
                params={"name": query_text, "count": 8, "language": "zh", "format": "json"},
            )
        except Exception as exc:  # noqa: BLE001 - fallback is best effort
            logger.info("roadbook_geo open-meteo error name=%s error=%s", clean, type(exc).__name__)
            continue
        if response.status_code != 200:
            logger.info("roadbook_geo open-meteo status=%s name=%s", response.status_code, clean)
            continue
        try:
            payload = response.json()
        except ValueError:
            continue
        rows = payload.get("results") if isinstance(payload, dict) else None
        if isinstance(rows, list):
            all_results.extend(item for item in rows if isinstance(item, dict))
    if not all_results:
        return None
    hint_text = _text(hint)
    best: tuple[Any, ...] | None = None
    best_result: dict[str, Any] | None = None
    for index, item in enumerate(all_results[:16]):
        if not isinstance(item, dict):
            continue
        try:
            lat = float(item.get("latitude"))
            lon = float(item.get("longitude"))
        except (TypeError, ValueError):
            continue
        if not (math.isfinite(lat) and math.isfinite(lon)):
            continue
        r_name = _text(item.get("name"))
        country_code = _text(item.get("country_code")).upper()
        name_match = 0 if r_name == clean else (1 if clean in r_name or r_name in clean else 2)
        hint_match = 0 if (not hint_text or hint_text in r_name or r_name in hint_text) else 1
        admin_text = " ".join(str(item.get(k) or "") for k in ("admin1", "admin2", "admin3"))
        if hint_text and hint_text in admin_text:
            hint_match = 0
        feature = _text(item.get("feature_code")).upper()
        feature_rank = 0 if feature in ("PPLC", "PPLA", "PPLA2", "ADM1", "ADM2") else (1 if feature.startswith("PPL") else 2)
        population = item.get("population") or 0
        try:
            pop_rank = -int(population)
        except (TypeError, ValueError):
            pop_rank = 0
        # Prefer a result matching the destination hint, then admin-level places (PPLA2 city) over
        # similarly named villages, then the exact name, then population.
        rank = (hint_match if hint_text else 0, feature_rank, 0 if country_code == "CN" else 1, name_match, pop_rank, index)
        if best is None or rank < best:
            best = rank
            parts = [_text(item.get("country")) or country_code]
            for key in ("admin1", "admin2"):
                part = _text(item.get(key))
                if part and part not in parts:
                    parts.append(part)
            if r_name and r_name not in parts:
                parts.append(r_name)
            best_result = {
                "name": clean,
                "lat": lat,
                "lon": lon,
                "label": " ".join(parts[:4]),
                "osmValue": feature.lower() or "place",
            }
    return best_result




def _hint_primary(hint: str) -> str:
    """First meaningful token of a destination hint, e.g. "云南·大理·丽江" -> "云南"."""
    parts = [p.strip() for p in re.split(r"[·•,，/、\s\-—]+", _text(hint)) if p.strip()]
    return parts[0] if parts else ""


def _area_candidates(hint_primary: str) -> list[str]:
    if not hint_primary:
        return []
    names = [hint_primary]
    if not hint_primary.endswith(("省", "市", "区", "县", "州")):
        names += [hint_primary + "省", hint_primary + "市", hint_primary + "自治区"]
    return names[:4]


def _overpass_variants(clean: str) -> list[str]:
    base = re.sub(r"(国家级风景名胜区|风景名胜区|自然保护区|旅游区|风景区|国家公园|古镇|古城|景区)$", "", clean).strip()
    variants = [clean]
    if base and base != clean:
        variants += [base + "镇", base, base + "市"]
    else:
        variants += [clean + "镇", clean + "市", clean + "县"]
    out: list[str] = []
    for item in variants:
        item = item.strip()
        if item and item not in out and len(item) <= 40:
            out.append(item)
    return out[:6]


async def _overpass_geocode(
    client: "httpx.AsyncClient",
    base: str,
    name: str,
    hint: str = "",
) -> dict[str, Any] | None:
    """POI-level fallback via the OpenStreetMap Overpass API, scoped to the hinted province/city."""
    clean = _text(name)
    hint_primary = _hint_primary(hint)
    area_names = _area_candidates(hint_primary)
    if len(clean) < 2 or not area_names:
        return None
    area_sel = "".join(f'area["name"="{n}"][admin_level=4];' for n in area_names)
    area_sel = "(" + area_sel + ")->.hintArea;"
    variants = _overpass_variants(clean)
    parts = "".join(f'nwr(area.hintArea)["name"="{v}"];' for v in variants)
    query = f"[out:json][timeout:14];{area_sel}({parts});out center 24;"
    try:
        response = await client.post(base, data={"data": query})
    except Exception as exc:  # noqa: BLE001 - fallback is best effort
        logger.info("roadbook_geo overpass error name=%s error=%s", clean, type(exc).__name__)
        return None
    if response.status_code != 200:
        logger.info("roadbook_geo overpass status=%s name=%s", response.status_code, clean)
        return None
    try:
        payload = response.json()
    except ValueError:
        return None
    elements = payload.get("elements") if isinstance(payload, dict) else None
    if not isinstance(elements, list) or not elements:
        return None
    base_name = re.sub(r"(国家级风景名胜区|风景名胜区|自然保护区|旅游区|风景区|国家公园|古镇|古城|景区)$", "", clean)
    best: tuple[Any, ...] | None = None
    best_result: dict[str, Any] | None = None
    for index, el in enumerate(elements[:24]):
        if not isinstance(el, dict):
            continue
        tags = el.get("tags") if isinstance(el.get("tags"), dict) else {}
        r_name = _text(str(tags.get("name") or ""))
        lat = el.get("lat")
        lon = el.get("lon")
        if lat is None or lon is None:
            center = el.get("center") if isinstance(el.get("center"), dict) else {}
            lat, lon = center.get("lat"), center.get("lon")
        try:
            lat_f, lon_f = float(lat), float(lon)
        except (TypeError, ValueError):
            continue
        if not (math.isfinite(lat_f) and math.isfinite(lon_f)):
            continue
        name_rank = 0 if r_name == clean else (1 if base_name and r_name == base_name else 2)
        place = _text(str(tags.get("place") or "")).lower()
        tourism = _text(str(tags.get("tourism") or "")).lower()
        if place in ("city", "town", "municipality"):
            kind_rank = 0
        elif place in ("village", "hamlet", "suburb", "neighbourhood", "locality", "county"):
            kind_rank = 1
        elif tourism in ("attraction", "viewpoint", "theme_park", "zoo", "museum", "artwork"):
            kind_rank = 1
        else:
            kind_rank = 2
        try:
            pop_rank = -int(str(tags.get("population") or "0").replace(",", ""))
        except (TypeError, ValueError):
            pop_rank = 0
        type_rank = 0 if el.get("type") == "node" else (1 if el.get("type") == "way" else 2)
        rank = (name_rank, kind_rank, pop_rank, type_rank, index)
        if best is None or rank < best:
            best = rank
            label_bits = [b for b in ("中国", hint_primary, r_name) if b]
            best_result = {
                "name": clean,
                "lat": lat_f,
                "lon": lon_f,
                "label": " ".join(label_bits),
                "osmValue": place or tourism or "place",
            }
    return best_result


async def geocode_place(name: str, hint: str = "") -> dict[str, Any] | None:
    """Resolve a place name with Photon. Returns None on any failure, never raises."""
    started = time.monotonic()
    clean = _text(name) if isinstance(name, str) else ""
    try:
        if not clean:
            return None
        hint_text = hint if isinstance(hint, str) else ""
        async with _new_client(_DEFAULT_TIMEOUT) as client:
            try:
                result = await _geocode_core(
                    client, _photon_base(), clean, hint_text, original_name=name
                )
            except Exception:  # noqa: BLE001 - Photon is primed, Open-Meteo is the fallback
                result = None
            if result is None:
                result = await _open_meteo_geocode(client, _open_meteo_base(), clean, hint_text)
            hp = _hint_primary(hint_text)
            if hp and (result is None or hp not in str(result.get("label") or "")):
                hit = await _overpass_geocode(client, _overpass_base(), clean, hint_text)
                if hit is not None:
                    result = hit
        elapsed_ms = int((time.monotonic() - started) * 1000)
        if result is None:
            logger.info("roadbook_geo geocode miss name=%s elapsedMs=%d", clean, elapsed_ms)
        else:
            logger.info(
                "roadbook_geo geocode ok name=%s label=%s lat=%.5f lon=%.5f elapsedMs=%d",
                clean,
                result["label"],
                result["lat"],
                result["lon"],
                elapsed_ms,
            )
        return result
    except Exception as exc:  # noqa: BLE001 - geocoding is best effort
        logger.info(
            "roadbook_geo geocode error name=%s error=%s elapsedMs=%d",
            clean,
            type(exc).__name__,
            int((time.monotonic() - started) * 1000),
        )
        return None


async def reverse_label(lat: float, lon: float) -> str:
    """Optional reverse lookup: readable place label for a coordinate, or "" on failure."""
    started = time.monotonic()
    try:
        lat_f = float(lat)
        lon_f = float(lon)
        if not (math.isfinite(lat_f) and math.isfinite(lon_f)):
            return ""
        if not (-90.0 <= lat_f <= 90.0 and -180.0 <= lon_f <= 180.0):
            return ""
        async with _new_client(_DEFAULT_TIMEOUT) as client:
            payload = await _photon_get_json(
                client,
                f"{_photon_base()}/reverse",
                {"lat": f"{lat_f:.6f}", "lon": f"{lon_f:.6f}"},
            )
        features = payload.get("features") if isinstance(payload, dict) else None
        if not isinstance(features, list):
            return ""
        for feature in features:
            props = feature.get("properties") if isinstance(feature, dict) else None
            if isinstance(props, dict):
                label = _build_label(props)
                if label:
                    logger.info(
                        "roadbook_geo reverse ok lat=%.5f lon=%.5f elapsedMs=%d",
                        lat_f,
                        lon_f,
                        int((time.monotonic() - started) * 1000),
                    )
                    return label
        return ""
    except Exception as exc:  # noqa: BLE001 - reverse lookup is best effort
        logger.info(
            "roadbook_geo reverse error error=%s elapsedMs=%d",
            type(exc).__name__,
            int((time.monotonic() - started) * 1000),
        )
        return ""


# ---------------------------------------------------------------------------
# Geometry thinning + OSRM parsing
# ---------------------------------------------------------------------------


def _clean_coords(raw: Any) -> list[tuple[float, float]]:
    coords: list[tuple[float, float]] = []
    if not isinstance(raw, (list, tuple)):
        return coords
    for item in raw:
        if not isinstance(item, (list, tuple)) or len(item) < 2:
            continue
        try:
            lon = float(item[0])
            lat = float(item[1])
        except (TypeError, ValueError):
            continue
        if not (math.isfinite(lon) and math.isfinite(lat)):
            continue
        if lon < -180.0 or lon > 180.0 or lat < -90.0 or lat > 90.0:
            continue
        coords.append((lon, lat))
    return coords


def _haversine_km(lon1: float, lat1: float, lon2: float, lat2: float) -> float:
    radius = 6371.0088
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    dphi = phi2 - phi1
    dlambda = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2.0) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2.0) ** 2
    return 2.0 * radius * math.asin(min(1.0, math.sqrt(a)))


def _nearest_index(coords: list[tuple[float, float]], lon: float, lat: float) -> int:
    best_index = 0
    best_distance: float | None = None
    for index, (x, y) in enumerate(coords):
        dx = x - lon
        dy = y - lat
        distance = dx * dx + dy * dy
        if best_distance is None or distance < best_distance:
            best_distance = distance
            best_index = index
    return best_index


def _thin_geometry(
    coords: Any, nodes: Any, max_points: int = _MAX_GEOMETRY_POINTS
) -> list[list[float]]:
    """Thin a [lon, lat] polyline to <= max_points while keeping its ends and
    the geometry points nearest to each route node, then fill the remaining
    budget with points equidistant along the polyline by arc length."""
    points = [(float(lon), float(lat)) for lon, lat in coords]
    limit = max(2, int(max_points))
    if len(points) <= limit:
        return [[lon, lat] for lon, lat in points]
    total = len(points)

    anchors: set[int] = {0, total - 1}
    for node in nodes or []:
        if not isinstance(node, dict):
            continue
        try:
            lon = float(node.get("lon"))
            lat = float(node.get("lat"))
        except (TypeError, ValueError):
            continue
        anchors.add(_nearest_index(points, lon, lat))
    if len(anchors) > limit:
        interior = sorted(anchors - {0, total - 1})
        keep = {0, total - 1}
        slots = limit - 2
        if slots > 0 and interior:
            for slot in range(slots):
                pos = 0 if slots == 1 else round(slot * (len(interior) - 1) / (slots - 1))
                keep.add(interior[int(pos)])
        anchors = keep

    selected = set(anchors)
    remaining = limit - len(selected)
    if remaining > 0:
        cumulative = [0.0]
        for index in range(1, total):
            cumulative.append(
                cumulative[-1]
                + _haversine_km(
                    points[index - 1][0], points[index - 1][1], points[index][0], points[index][1]
                )
            )
        total_km = cumulative[-1]
        if total_km > 0:
            targets = [total_km * (slot + 1) / (remaining + 1) for slot in range(remaining)]
            for target in targets:
                index = bisect.bisect_left(cumulative, target)
                index = min(max(index, 0), total - 1)
                if index in selected:
                    lo = index - 1
                    hi = index + 1
                    while lo >= 0 or hi < total:
                        if lo >= 0 and hi < total:
                            candidate = lo if (target - cumulative[lo]) <= (cumulative[hi] - target) else hi
                        elif lo >= 0:
                            candidate = lo
                        else:
                            candidate = hi
                        if candidate not in selected:
                            index = candidate
                            break
                        lo -= 1
                        hi += 1
                    else:
                        continue
                selected.add(index)
    return [[points[index][0], points[index][1]] for index in sorted(selected)]


async def _fetch_osrm(
    client: "httpx.AsyncClient", base: str, nodes: list[dict[str, Any]]
) -> tuple[dict[str, Any] | None, str]:
    waypoints = ";".join(
        f"{float(node['lon']):.6f},{float(node['lat']):.6f}" for node in nodes
    )
    url = f"{base}/route/v1/driving/{waypoints}"
    params = {
        "overview": "full",
        "geometries": "geojson",
        "alternatives": "false",
        "steps": "false",
        "annotations": "false",
    }
    response = await client.get(url, params=params)
    if response.status_code != 200:
        return None, f"OSRM HTTP {response.status_code}"
    try:
        payload = response.json()
    except ValueError:
        return None, "invalid OSRM response"
    if not isinstance(payload, dict):
        return None, "invalid OSRM response"
    code = _text(payload.get("code"))
    if code != "Ok":
        safe_code = "".join(ch for ch in code if ch.isalnum() or ch in "_- ")[:32]
        return None, f"OSRM code {safe_code}" if safe_code else "OSRM non-Ok response"
    routes = payload.get("routes")
    if not isinstance(routes, list) or not routes or not isinstance(routes[0], dict):
        return None, "OSRM returned no route"
    route = routes[0]
    geometry = route.get("geometry")
    raw_coords = geometry.get("coordinates") if isinstance(geometry, dict) else geometry
    coords = _clean_coords(raw_coords)
    if len(coords) < 2:
        return None, "invalid OSRM geometry"
    raw_legs = route.get("legs")
    needed_legs = len(nodes) - 1
    if not isinstance(raw_legs, list) or len(raw_legs) < needed_legs:
        return None, "invalid OSRM legs"
    legs: list[dict[str, Any]] = []
    for index in range(needed_legs):
        leg = raw_legs[index]
        if not isinstance(leg, dict):
            return None, "invalid OSRM legs"
        try:
            distance_m = float(leg.get("distance"))
            duration_s = float(leg.get("duration"))
        except (TypeError, ValueError):
            return None, "invalid OSRM legs"
        if not (math.isfinite(distance_m) and math.isfinite(duration_s)) or distance_m < 0 or duration_s < 0:
            return None, "invalid OSRM legs"
        legs.append(
            {
                "from": nodes[index]["name"],
                "to": nodes[index + 1]["name"],
                "distanceKm": round(distance_m / 1000.0, 1),
                "durationMin": int(round(duration_s / 60.0)),
            }
        )
    try:
        total_m = float(route.get("distance"))
        total_s = float(route.get("duration"))
    except (TypeError, ValueError):
        return None, "invalid OSRM totals"
    if not (math.isfinite(total_m) and math.isfinite(total_s)) or total_m < 0 or total_s < 0:
        return None, "invalid OSRM totals"
    total = {
        "distanceKm": round(total_m / 1000.0, 1),
        "durationMin": int(round(total_s / 60.0)),
    }
    return {"coords": coords, "legs": legs, "total": total}, ""


# ---------------------------------------------------------------------------
# Cache
# ---------------------------------------------------------------------------


def _cache_get(key: tuple[str, ...]) -> dict[str, Any] | None:
    entry = _CACHE.get(key)
    if entry is None:
        return None
    expires_at, payload = entry
    if expires_at <= time.monotonic():
        _CACHE.pop(key, None)
        return None
    return copy.deepcopy(payload)


def _cache_put(key: tuple[str, ...], payload: dict[str, Any]) -> None:
    now = time.monotonic()
    for stale_key in [k for k, (expires_at, _) in _CACHE.items() if expires_at <= now]:
        _CACHE.pop(stale_key, None)
    if key not in _CACHE and len(_CACHE) >= _CACHE_MAX_ENTRIES:
        oldest_key = min(_CACHE, key=lambda k: _CACHE[k][0])
        _CACHE.pop(oldest_key, None)
    _CACHE[key] = (now + _CACHE_TTL_SECONDS, copy.deepcopy(payload))


def _same_point(first: dict[str, Any], second: dict[str, Any]) -> bool:
    try:
        return (
            abs(float(first["lat"]) - float(second["lat"])) < 1e-6
            and abs(float(first["lon"]) - float(second["lon"])) < 1e-6
        )
    except (KeyError, TypeError, ValueError):
        return False


# ---------------------------------------------------------------------------
# Public route builder
# ---------------------------------------------------------------------------


async def build_route_geo(
    names: list[str], destination: str = "", *, timeout: float = 8.0
) -> dict[str, Any]:
    """Geocode places with Photon and fetch real driving geometry from OSRM.

    Returns {"status": "ok", ...} on success or a compact
    {"status": "unavailable", "reason": "..."} on any failure; never raises.
    Successful results are cached in-process for 6 hours keyed by
    tuple(names) + (destination,).
    """
    started = time.monotonic()
    try:
        if isinstance(names, str):
            raw_names: list[Any] = [names]
        elif isinstance(names, (list, tuple)):
            raw_names = list(names)
        else:
            return _unavailable("invalid places", started)
        destination_text = destination.strip() if isinstance(destination, str) else ""
        cache_key = tuple(str(item) for item in raw_names) + (destination_text,)
        cached = _cache_get(cache_key)
        if cached is not None:
            logger.info(
                "roadbook_geo cache hit places=%d elapsedMs=%d",
                len(raw_names),
                int((time.monotonic() - started) * 1000),
            )
            return cached

        places: list[str] = []
        for item in raw_names:
            if isinstance(item, str):
                text = item.strip()
            elif item is None:
                text = ""
            else:
                text = str(item).strip()
            if text:
                places.append(text)
        if len(places) < 2:
            return _unavailable("fewer than 2 places", started)
        if httpx is None:
            return _unavailable("httpx unavailable", started)

        timeout_s = _coerce_timeout(timeout)
        photon_base = _photon_base()
        osrm_base = _osrm_base()
        open_meteo_base = _open_meteo_base()
        overpass_base = _overpass_base()
        hint_primary = _hint_primary(destination_text)
        nodes: list[dict[str, Any]] = []
        osrm: dict[str, Any] | None = None
        osrm_reason = ""
        used_geocoders: set[str] = set()
        try:
            photon_timeout = min(timeout_s, _PHOTON_TIMEOUT_CAP)
            async with _new_client(timeout_s) as client, _new_client(photon_timeout) as photon_client:
                photon_alive = True
                for place in places:
                    geocoded: dict[str, Any] | None = None
                    if photon_alive:
                        try:
                            geocoded = await _geocode_core(
                                photon_client, photon_base, place, destination_text, original_name=place
                            )
                        except (httpx.TimeoutException, httpx.HTTPError) as exc:
                            # Photon down/blocked: stop trying it for the remaining places in this call.
                            photon_alive = False
                            logger.info("roadbook_geo photon unreachable (%s); falling back to Open-Meteo", type(exc).__name__)
                            geocoded = None
                        if geocoded is not None:
                            used_geocoders.add("Photon")
                    if geocoded is None:
                        geocoded = await _open_meteo_geocode(client, open_meteo_base, place, destination_text)
                        if geocoded is not None:
                            used_geocoders.add("Open-Meteo")
                    if hint_primary and (geocoded is None or hint_primary not in str(geocoded.get("label") or "")):
                        # Same-name places in other provinces are common (e.g. 大理/沙溪); ask the
                        # OSM Overpass API for a match inside the hinted destination instead.
                        overpass_hit = await _overpass_geocode(client, overpass_base, place, destination_text)
                        if overpass_hit is not None:
                            geocoded = overpass_hit
                            used_geocoders.add("Overpass (OSM)")
                        elif geocoded is not None:
                            logger.info("roadbook_geo dropped off-hint result place=%s label=%s", place, geocoded.get("label"))
                            geocoded = None
                    if geocoded is None:
                        logger.info("roadbook_geo unresolved place=%s", place)
                        continue
                    if nodes and _same_point(nodes[-1], geocoded):
                        logger.info("roadbook_geo skipped adjacent duplicate place=%s", place)
                        continue
                    nodes.append(
                        {
                            "name": geocoded["name"],
                            "lat": geocoded["lat"],
                            "lon": geocoded["lon"],
                            "label": geocoded["label"],
                        }
                    )
                if len(nodes) < 2:
                    return _unavailable("fewer than 2 resolvable places", started)
                osrm, osrm_reason = await _fetch_osrm(client, osrm_base, nodes)
        except httpx.TimeoutException:
            return _unavailable("request timed out", started)
        except httpx.HTTPError as exc:
            return _unavailable(f"request failed: {type(exc).__name__}", started)
        if osrm is None:
            return _unavailable(osrm_reason or "OSRM routing failed", started)

        geometry = _thin_geometry(osrm["coords"], nodes, _MAX_GEOMETRY_POINTS)
        result: dict[str, Any] = {
            "status": "ok",
            "source": SOURCE,
            "attribution": ("路线几何 © OpenStreetMap contributors · OSRM；地名解析："
                            + (" + ".join(name for name in ("Photon", "Overpass (OSM)", "Open-Meteo") if name in used_geocoders)
                               or "OpenStreetMap")),
            "nodes": nodes,
            "geometry": geometry,
            "legs": osrm["legs"],
            "total": osrm["total"],
            "fetchedAt": _utc_now_iso(),
            "reason": "",
        }
        _cache_put(cache_key, result)
        logger.info(
            "roadbook_geo ok places=%d nodes=%d rawPoints=%d points=%d distanceKm=%s durationMin=%s elapsedMs=%d",
            len(places),
            len(nodes),
            len(osrm["coords"]),
            len(geometry),
            result["total"]["distanceKm"],
            result["total"]["durationMin"],
            int((time.monotonic() - started) * 1000),
        )
        return result
    except Exception as exc:  # noqa: BLE001 - contract: never raise
        return _unavailable(f"internal error: {type(exc).__name__}", started)


__all__ = ["ATTRIBUTION", "build_route_geo", "geocode_place", "reverse_label"]

"""Unit tests for the Photon + OSRM roadbook geometry module.

Run inside the chat-api container (httpx available):
    python tests/test_roadbook_geo.py
Pure helpers also run on a bare host without httpx (HTTP tests are skipped).
"""
import asyncio
import copy
import json
import math
import os
import sys
import time
import unittest
from datetime import datetime
from unittest.mock import patch

_SERVICE_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _SERVICE_ROOT not in sys.path:
    sys.path.insert(0, _SERVICE_ROOT)

from app.enterprise_capabilities.roadbook import geo

HAS_HTTPX = geo.httpx is not None


class FakeResponse:
    def __init__(self, status_code=200, payload=None, text=None):
        self.status_code = status_code
        self._payload = payload
        if text is not None:
            self.text = text
        else:
            self.text = json.dumps(payload if payload is not None else {}, ensure_ascii=False)

    def json(self):
        if self._payload is None:
            raise ValueError("response has no JSON payload")
        return copy.deepcopy(self._payload)


class FakeAsyncClient:
    def __init__(self, handler, **kwargs):
        self.handler = handler
        self.kwargs = kwargs
        self.requests = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False

    async def get(self, url, params=None):
        call = {"url": url, "params": dict(params or {})}
        self.requests.append(call)
        result = self.handler(url, dict(params or {}))
        if isinstance(result, BaseException):
            raise result
        return result


def feature(name, lon, lat, *, city=None, state="云南省", country="中国", cc="CN", osm_value="city"):
    props = {
        "name": name,
        "state": state,
        "country": country,
        "countrycode": cc,
        "osm_value": osm_value,
    }
    if city is not None:
        props["city"] = city
    return {"type": "Feature", "properties": props, "geometry": {"type": "Point", "coordinates": [lon, lat]}}


def photon_handler(url, params):
    if params.get("lang") == "zh":
        return FakeResponse(400, {"lang": [{"message": "Language is not supported. Supported are: default, de, en, fr"}]})
    if not url.endswith("/api"):
        return FakeResponse(404, {"error": "not found"})
    q = params.get("q", "")
    if q.startswith("昆明"):
        return FakeResponse(200, {"features": [
            feature("昆明", 102.72, 25.01, osm_value="railway"),
            feature("昆明市", 102.7169061, 25.0399353, osm_value="city"),
        ]})
    if q.startswith("大理"):
        return FakeResponse(200, {"features": [
            feature("大理", 100.24, 25.59, osm_value="railway"),
            feature("大理白族自治州", 100.2651597, 25.6074778, osm_value="region"),
            feature("大理市", 100.2468841, 25.5969683, osm_value="city"),
        ]})
    if q.startswith("丽江"):
        return FakeResponse(200, {"features": [
            feature("丽江市", 100.2249797, 26.8595868, osm_value="city"),
            feature("丽江", 100.2512118, 26.8143271, osm_value="railway"),
        ]})
    return FakeResponse(200, {"features": []})


def osrm_handler(url, params):
    waypoint_text = url.split("/driving/", 1)[1]
    waypoints = waypoint_text.split(";")
    count = len(waypoints)
    total_points = 600
    start_lon, start_lat = [float(x) for x in waypoints[0].split(",")]
    end_lon, end_lat = [float(x) for x in waypoints[-1].split(",")]
    coords = []
    for i in range(total_points):
        t = i / (total_points - 1)
        coords.append([
            round(start_lon + (end_lon - start_lon) * t, 6),
            round(start_lat + (end_lat - start_lat) * t + math.sin(t * math.pi) * 0.05, 6),
        ])
    for k, waypoint in enumerate(waypoints):
        idx = round(k * (total_points - 1) / (count - 1))
        lon, lat = [float(x) for x in waypoint.split(",")]
        coords[idx] = [lon, lat]
    if count == 3:
        leg_defs = [(311833.8, 12805.2), (174869.2, 7430.9)]
        total_m, total_s = 486703.0, 20236.1
    else:
        leg_defs = [(100000.0, 3600.0) for _ in range(count - 1)]
        total_m = sum(distance for distance, _ in leg_defs)
        total_s = sum(duration for _, duration in leg_defs)
    return FakeResponse(200, {
        "code": "Ok",
        "routes": [{
            "distance": total_m,
            "duration": total_s,
            "geometry": {"type": "LineString", "coordinates": coords},
            "legs": [{"distance": d, "duration": s} for d, s in leg_defs],
        }],
    })


class _HttpTestBase(unittest.TestCase):
    def setUp(self):
        geo._CACHE.clear()
        self.addCleanup(geo._CACHE.clear)
        env = patch.dict(os.environ, {
            "MOVO_PHOTON_BASE": "https://photon.test",
            "MOVO_OSRM_BASE": "https://osrm.test",
        })
        env.start()
        self.addCleanup(env.stop)

    def patch_client(self, handler):
        created = []

        def factory(*args, **kwargs):
            client = FakeAsyncClient(handler, **kwargs)
            created.append(client)
            return client

        patcher = patch.object(geo.httpx, "AsyncClient", factory)
        patcher.start()
        self.addCleanup(patcher.stop)
        return created


@unittest.skipUnless(HAS_HTTPX, "httpx is not installed")
class BuildRouteGeoTests(_HttpTestBase):
    def _success_created(self):
        return self.patch_client(
            lambda url, params: photon_handler(url, params) if "/api" in url else osrm_handler(url, params)
        )

    def test_success_contract_geometry_thinning_and_cache(self):
        created = self._success_created()
        first = asyncio.run(geo.build_route_geo(["昆明", "大理", "丽江"], "云南"))
        self.assertEqual(first["status"], "ok", first)
        self.assertEqual(first["source"], "OpenStreetMap / OSRM")
        self.assertEqual(first["attribution"], "路线几何 © OpenStreetMap contributors · OSRM；地名解析：Photon")
        self.assertEqual(first["reason"], "")
        self.assertEqual([n["name"] for n in first["nodes"]], ["昆明", "大理", "丽江"])
        self.assertEqual(
            [n["label"] for n in first["nodes"]],
            ["中国 云南省 昆明市", "中国 云南省 大理白族自治州", "中国 云南省 丽江市"],
        )
        for node in first["nodes"]:
            self.assertEqual(set(node), {"name", "lat", "lon", "label"})
            self.assertIsInstance(node["lat"], float)
            self.assertIsInstance(node["lon"], float)

        geometry = first["geometry"]
        self.assertLessEqual(len(geometry), 400)
        self.assertEqual(len(geometry), 400)
        self.assertEqual(geometry[0], [102.716906, 25.039935])
        self.assertEqual(geometry[-1], [100.22498, 26.859587])
        for node in first["nodes"]:
            nearest = min(math.hypot(lon - node["lon"], lat - node["lat"]) for lon, lat in geometry)
            self.assertLess(nearest, 1e-4)

        self.assertEqual(len(first["legs"]), 2)
        self.assertEqual(first["legs"][0], {"from": "昆明", "to": "大理", "distanceKm": 311.8, "durationMin": 213})
        self.assertEqual(first["legs"][1], {"from": "大理", "to": "丽江", "distanceKm": 174.9, "durationMin": 124})
        self.assertEqual(first["total"], {"distanceKm": 486.7, "durationMin": 337})
        self.assertTrue(first["fetchedAt"].endswith("Z"))
        parsed = datetime.fromisoformat(first["fetchedAt"].replace("Z", "+00:00"))
        self.assertIsNotNone(parsed.tzinfo)

        # Two clients: the main one (Open-Meteo/OSRM, full timeout) and a short-timeout Photon client.
        self.assertEqual(len(created), 2)
        client = created[0]
        photon_client = created[1]
        self.assertEqual(client.kwargs["timeout"], 8.0)
        self.assertIs(client.kwargs["trust_env"], False)
        self.assertEqual(client.kwargs["headers"], {"User-Agent": "MOVO-Roadbook/1.0 (OpenStreetMap contributors)"})
        self.assertEqual(photon_client.kwargs["timeout"], 3.0)
        photon_calls = [c for c in photon_client.requests if "/api" in c["url"]]
        self.assertEqual(len(photon_calls), 6)
        self.assertTrue(all(c["url"].startswith("https://photon.test/api") for c in photon_calls))
        self.assertEqual(photon_calls[0]["params"]["limit"], 3)
        self.assertEqual(photon_calls[0]["params"]["lang"], "zh")
        self.assertNotIn("lang", photon_calls[1]["params"])
        osrm_calls = [c for c in client.requests if "/route/v1/driving/" in c["url"]]
        self.assertEqual(len(osrm_calls), 1)
        self.assertTrue(osrm_calls[0]["url"].startswith("https://osrm.test/route/v1/driving/"))
        self.assertEqual(osrm_calls[0]["params"], {
            "overview": "full",
            "geometries": "geojson",
            "alternatives": "false",
            "steps": "false",
            "annotations": "false",
        })
        self.assertEqual(len(osrm_calls[0]["url"].split("/driving/", 1)[1].split(";")), 3)

        calls_before = len(client.requests) + len(photon_client.requests)
        second = asyncio.run(geo.build_route_geo(["昆明", "大理", "丽江"], "云南"))
        self.assertEqual(second, first)
        self.assertEqual(len(client.requests) + len(photon_client.requests), calls_before)
        self.assertEqual(len(created), 2)
        second["nodes"][0]["name"] = "changed"
        second["total"]["distanceKm"] = -1
        third = asyncio.run(geo.build_route_geo(["昆明", "大理", "丽江"], "云南"))
        self.assertEqual(third["nodes"][0]["name"], "昆明")
        self.assertEqual(third["total"]["distanceKm"], 486.7)

        asyncio.run(geo.build_route_geo(["昆明", "大理", "丽江"], ""))
        self.assertEqual(len(created), 4)
        key = ("昆明", "大理", "丽江", "云南")
        _, payload = geo._CACHE[key]
        geo._CACHE[key] = (time.monotonic() - 1.0, payload)
        created_before = len(created)
        refreshed = asyncio.run(geo.build_route_geo(["昆明", "大理", "丽江"], "云南"))
        self.assertEqual(refreshed["status"], "ok")
        self.assertEqual(len(created), created_before + 2)
        self.assertGreater(geo._CACHE[key][0], time.monotonic())

    def test_adjacent_duplicate_coordinates_are_skipped_with_matching_legs(self):
        def handler(url, params):
            if "/api" in url:
                q = params.get("q", "")
                if q.startswith("昆明"):
                    return FakeResponse(200, {"features": [feature("昆明市", 102.7169061, 25.0399353)]})
                if q.startswith("大理"):
                    return FakeResponse(200, {"features": [feature("大理白族自治州", 100.2651597, 25.6074778, osm_value="region")]})
                return FakeResponse(200, {"features": []})
            return osrm_handler(url, params)

        created = self.patch_client(handler)
        result = asyncio.run(geo.build_route_geo(["昆明", "昆明", "大理"]))
        self.assertEqual(result["status"], "ok", result)
        self.assertEqual([n["name"] for n in result["nodes"]], ["昆明", "大理"])
        self.assertEqual(len(result["legs"]), 1)
        self.assertEqual(result["legs"][0], {"from": "昆明", "to": "大理", "distanceKm": 100.0, "durationMin": 60})
        osrm_call = [c for c in created[0].requests if "/route/v1/driving/" in c["url"]][0]
        self.assertEqual(len(osrm_call["url"].split("/driving/", 1)[1].split(";")), 2)

    def test_unavailable_paths(self):
        created = self.patch_client(lambda url, params: FakeResponse(200, {"features": []}))
        result = asyncio.run(geo.build_route_geo(["不存在的火星地名xyz"]))
        self.assertEqual(result, {"status": "unavailable", "reason": "fewer than 2 places"})
        self.assertEqual(created, [])

        def partial(url, params):
            if "/api" in url:
                if params.get("q", "").startswith("昆明"):
                    return FakeResponse(200, {"features": [feature("昆明市", 102.7169061, 25.0399353)]})
                return FakeResponse(200, {"features": []})
            return osrm_handler(url, params)

        created = self.patch_client(partial)
        result = asyncio.run(geo.build_route_geo(["昆明", "不存在的火星地名xyz"]))
        self.assertEqual(result, {"status": "unavailable", "reason": "fewer than 2 resolvable places"})
        self.assertTrue(all("/route/v1/driving/" not in c["url"] for c in created[0].requests))

        def both_missing(url, params):
            return FakeResponse(200, {"features": []})

        self.patch_client(both_missing)
        result = asyncio.run(geo.build_route_geo(["不存在甲", "不存在乙"]))
        self.assertEqual(result, {"status": "unavailable", "reason": "fewer than 2 resolvable places"})

    def test_osrm_failures_return_unavailable_without_raising(self):
        def photon(url, params):
            if params.get("q", "").startswith("昆明"):
                return FakeResponse(200, {"features": [feature("昆明市", 102.7169061, 25.0399353)]})
            return FakeResponse(200, {"features": [feature("大理白族自治州", 100.2651597, 25.6074778, osm_value="region")]})

        self.patch_client(lambda url, params: photon(url, params) if "/api" in url else FakeResponse(200, {"code": "NoRoute", "routes": []}))
        result = asyncio.run(geo.build_route_geo(["昆明", "大理"]))
        self.assertEqual(result, {"status": "unavailable", "reason": "OSRM code NoRoute"})

        self.patch_client(lambda url, params: photon(url, params) if "/api" in url else FakeResponse(200, {"code": "Ok", "routes": []}))
        result = asyncio.run(geo.build_route_geo(["昆明", "大理"]))
        self.assertEqual(result, {"status": "unavailable", "reason": "OSRM returned no route"})

        self.patch_client(lambda url, params: photon(url, params) if "/api" in url else FakeResponse(502, {"error": "bad gateway"}))
        result = asyncio.run(geo.build_route_geo(["昆明", "大理"]))
        self.assertEqual(result, {"status": "unavailable", "reason": "OSRM HTTP 502"})

        self.patch_client(lambda url, params: photon(url, params) if "/api" in url else geo.httpx.TimeoutException("slow"))
        result = asyncio.run(geo.build_route_geo(["昆明", "大理"]))
        self.assertEqual(result, {"status": "unavailable", "reason": "request timed out"})

        self.patch_client(lambda url, params: photon(url, params) if "/api" in url else RuntimeError("bug"))
        result = asyncio.run(geo.build_route_geo(["昆明", "大理"]))
        self.assertEqual(result, {"status": "unavailable", "reason": "internal error: RuntimeError"})


@unittest.skipUnless(HAS_HTTPX, "httpx is not installed")
class GeocodeTests(_HttpTestBase):
    def test_geocode_language_fallback_and_result_shape(self):
        seen = []

        def handler(url, params):
            seen.append(dict(params))
            if params.get("lang") == "zh":
                return FakeResponse(400, {"lang": [{"message": "Language is not supported. Supported are: default, de, en, fr"}]})
            return FakeResponse(200, {"features": [feature("昆明市", 102.7169061, 25.0399353)]})

        self.patch_client(handler)
        result = asyncio.run(geo.geocode_place("昆明"))
        self.assertIsNotNone(result)
        self.assertEqual(result["name"], "昆明")
        self.assertEqual(result["osmValue"], "city")
        self.assertEqual(result["label"], "中国 云南省 昆明市")
        self.assertAlmostEqual(result["lat"], 25.0399353)
        self.assertAlmostEqual(result["lon"], 102.7169061)
        self.assertEqual(len(seen), 2)
        self.assertEqual(seen[0]["lang"], "zh")
        self.assertEqual(seen[0]["limit"], 3)
        self.assertNotIn("lang", seen[1])

    def test_geocode_hint_disambiguates_and_is_skipped_when_contained(self):
        queries = []

        def handler(url, params):
            queries.append(params.get("q"))
            if params.get("q") == "古城":
                return FakeResponse(200, {"features": [feature("古城", 135.0, 35.0, state="Kyoto", country="Japan", cc="JP", osm_value="locality")]})
            if params.get("q") == "古城, 云南":
                return FakeResponse(200, {"features": [feature("古城", 100.2, 26.8, osm_value="town")]})
            if params.get("q") == "云南古城":
                return FakeResponse(200, {"features": [feature("云南古城", 100.2, 26.8, osm_value="town")]})
            return FakeResponse(200, {"features": []})

        self.patch_client(handler)
        result = asyncio.run(geo.geocode_place("古城", "云南"))
        self.assertIsNotNone(result)
        self.assertAlmostEqual(result["lat"], 26.8)
        self.assertEqual(result["label"], "中国 云南省 古城")
        self.assertEqual(queries, ["古城", "古城, 云南"])

        queries.clear()
        contained = asyncio.run(geo.geocode_place("云南古城", "云南"))
        self.assertIsNotNone(contained)
        self.assertEqual(queries, ["云南古城"])

    def test_geocode_failures_return_none(self):
        self.patch_client(lambda url, params: FakeResponse(500, {"error": "boom"}))
        self.assertIsNone(asyncio.run(geo.geocode_place("火星")))
        self.patch_client(lambda url, params: RuntimeError("boom"))
        self.assertIsNone(asyncio.run(geo.geocode_place("火星")))
        self.assertIsNone(asyncio.run(geo.geocode_place("")))

    def test_reverse_label_returns_label_and_never_raises(self):
        seen = []

        def handler(url, params):
            seen.append((url, dict(params)))
            return FakeResponse(200, {"features": [feature("大理市", 100.2468841, 25.5969683, city="大理市")]})

        self.patch_client(handler)
        label = asyncio.run(geo.reverse_label(25.5969683, 100.2468841))
        self.assertEqual(label, "中国 云南省 大理市")
        self.assertTrue(seen[0][0].endswith("/reverse"))
        self.patch_client(lambda url, params: RuntimeError("boom"))
        self.assertEqual(asyncio.run(geo.reverse_label(25.59, 100.24)), "")


class GeometryHelperTests(unittest.TestCase):
    def test_thin_geometry_keeps_ends_and_node_anchors_and_limit(self):
        coords = [[100.0 + i * 0.01, 30.0 + math.sin(i / 80.0) * 0.05] for i in range(1500)]
        node_indices = [0, 333, 777, 1499]
        nodes = [{"lon": coords[i][0], "lat": coords[i][1]} for i in node_indices]
        thinned = geo._thin_geometry(coords, nodes, 400)
        self.assertLessEqual(len(thinned), 400)
        self.assertEqual(thinned[0], coords[0])
        self.assertEqual(thinned[-1], coords[-1])
        lookup = {tuple(point) for point in thinned}
        for i in node_indices:
            self.assertIn(tuple(coords[i]), lookup)
        cursor = 0
        for point in thinned:
            while cursor < len(coords) and coords[cursor] != point:
                cursor += 1
            self.assertLess(cursor, len(coords))
            cursor += 1
        self.assertEqual(len(lookup), len(thinned))

    def test_thin_geometry_short_input_is_returned_unchanged(self):
        coords = [[100.0, 30.0], [100.1, 30.1], [100.2, 30.2]]
        out = geo._thin_geometry(coords, [{"lon": 100.0, "lat": 30.0}], 400)
        self.assertEqual(out, coords)
        out[0][0] = -1.0
        self.assertEqual(coords[0][0], 100.0)

    def test_thin_geometry_respects_limit_even_with_many_nodes(self):
        coords = [[100.0 + i * 0.01, 30.0] for i in range(1000)]
        nodes = [{"lon": coords[i][0], "lat": coords[i][1]} for i in range(0, 1000, 50)]
        out = geo._thin_geometry(coords, nodes, 8)
        self.assertLessEqual(len(out), 8)
        self.assertEqual(out[0], coords[0])
        self.assertEqual(out[-1], coords[-1])

    def test_pick_photon_result_priority(self):
        features = [
            feature("昆明", 102.72, 25.01, osm_value="railway"),
            feature("昆明市", 102.7169061, 25.0399353, osm_value="city"),
            feature("昆明", 135.0, 35.0, cc="JP", state="Kyoto", country="Japan", osm_value="city"),
        ]
        picked = geo._pick_photon_result(features, "昆明")
        self.assertEqual(picked["name"], "昆明")
        self.assertEqual(picked["osmValue"], "city")
        self.assertAlmostEqual(picked["lat"], 25.0399353)
        self.assertEqual(picked["label"], "中国 云南省 昆明市")

        picked = geo._pick_photon_result([
            feature("别的城市", 110.0, 30.0, osm_value="city"),
            feature("昆明", 135.0, 35.0, cc="JP", state="Kyoto", country="Japan", osm_value="city"),
        ], "昆明")
        self.assertEqual(picked["label"], "中国 云南省 别的城市")

        picked = geo._pick_photon_result([
            feature("Tokyo", 139.69, 35.68, cc="JP", state="Tokyo", country="Japan", osm_value="city"),
        ], "Tokyo")
        self.assertEqual(picked["label"], "Japan Tokyo")
        self.assertIsNone(geo._pick_photon_result([], "x"))

    def test_label_prefers_city_and_deduplicates(self):
        self.assertEqual(
            geo._build_label({"country": "中国", "state": "云南省", "city": "大理市", "name": "大理"}),
            "中国 云南省 大理市",
        )
        self.assertEqual(
            geo._build_label({"country": "中国", "state": "云南省", "name": "大理白族自治州"}),
            "中国 云南省 大理白族自治州",
        )
        self.assertEqual(geo._build_label({"country": "中国", "state": "北京市", "city": "北京市"}), "中国 北京市")
        self.assertEqual(geo._build_label({}), "")

    def test_clean_coords_filters_invalid_points(self):
        cleaned = geo._clean_coords([[100.0, 25.0], ["bad", 1], [181.0, 25.0], [100.1, 25.1], None])
        self.assertEqual(cleaned, [(100.0, 25.0), (100.1, 25.1)])


if __name__ == "__main__":
    unittest.main(verbosity=2)

"""Fetch and cache real OpenStreetMap geometry for Pripyat + River Port (51.400..51.4115, 30.0495..30.0755)."""

from __future__ import annotations

import json
from pathlib import Path
import urllib.parse
import urllib.request


OUT_DIR = Path(__file__).resolve().parent / "osm_cache"
OUT_JSON = OUT_DIR / "pripyat_osm.json"

# Covers Pripyat Center (Energetik, Hotel Polissya), Ferris Wheel, Stadium, Soviet panel blocks, and River Port!
BBOX = (51.4000, 30.0495, 51.4115, 30.0755)

OVERPASS_ENDPOINTS = (
    "https://maps.mail.ru/osm/tools/overpass/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
    "https://overpass-api.de/api/interpreter",
)


def fetch_pripyat_osm(force: bool = False) -> Path:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    if OUT_JSON.is_file() and not force and OUT_JSON.stat().st_size > 20_000:
        print(f"[OSM] Using cached {OUT_JSON} ({OUT_JSON.stat().st_size // 1024} KB)")
        return OUT_JSON

    s, w, n, e = BBOX
    query = (
        f"[out:json][timeout:30];"
        f"("
        f"way[building]({s},{w},{n},{e});"
        f"way[highway]({s},{w},{n},{e});"
        f"way[natural=water]({s},{w},{n},{e});"
        f");"
        f"out body;"
        f">;"
        f"out skel qt;"
    )
    payload = ("data=" + urllib.parse.quote(query)).encode("utf-8")

    last_err: Exception | None = None
    for url in OVERPASS_ENDPOINTS:
        try:
            print(f"[OSM] Querying {url} ...", flush=True)
            req = urllib.request.Request(
                url,
                data=payload,
                headers={"User-Agent": "drone-ai-pripyat-builder/1.0"},
            )
            raw = urllib.request.urlopen(req, timeout=50).read()
            parsed = json.loads(raw.decode("utf-8"))
            elems = parsed.get("elements", [])
            nodes = sum(1 for el in elems if el.get("type") == "node")
            ways = sum(1 for el in elems if el.get("type") == "way")
            blds = sum(1 for el in elems if el.get("type") == "way" and "building" in el.get("tags", {}))
            roads = sum(1 for el in elems if el.get("type") == "way" and "highway" in el.get("tags", {}))
            waters = sum(
                1
                for el in elems
                if el.get("type") == "way"
                and (el.get("tags", {}).get("natural") == "water" or "waterway" in el.get("tags", {}))
            )
            OUT_JSON.write_bytes(raw)
            print(
                f"[OSM] Saved {OUT_JSON} ({len(raw) // 1024} KB): "
                f"nodes={nodes}, ways={ways}, buildings={blds}, roads={roads}, waters={waters}",
                flush=True,
            )
            return OUT_JSON
        except Exception as exc:
            print(f"[OSM] Mirror failed ({url}): {exc}", flush=True)
            last_err = exc

    raise RuntimeError(f"All Overpass mirrors failed: {last_err}")


if __name__ == "__main__":
    fetch_pripyat_osm()

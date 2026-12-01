#!/usr/bin/env python3
# ==============================================================
# AGRO.MAGAZ — слім-версія GeoJSON областей України
# Джерело: EugeneBorshch/ukraine_geojson (MIT, OSM data).
# Вихід: data/ukraine.geojson — полігони 25 областей (код + укр. назва),
# координати округлені до 3 знаків (~110 м) — для карти та для
# точних NDVI-статистик Sentinel-2 у scripts/ndvi_sentinel.py.
# ==============================================================

import json
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = "https://raw.githubusercontent.com/EugeneBorshch/ukraine_geojson/master/UA_FULL_Ukraine.geojson"
OUT = ROOT / "data" / "ukraine.geojson"

# 'full' назви з OBLASTS_DATA у app.js → коди областей
CODE_BY_FULL = {
    "Львівська область": "lv", "Івано-Франківська область": "iv",
    "Тернопільська область": "te", "Хмельницька область": "km",
    "Рівненська область": "rn", "Волинська область": "vo",
    "Закарпатська область": "zk", "Чернівецька область": "cv",
    "Київська область": "kv", "Вінницька область": "vn",
    "Черкаська область": "ck", "Кіровоградська область": "kl",
    "Полтавська область": "pl", "Житомирська область": "zh",
    "Чернігівська область": "ch", "Сумська область": "su",
    "Харківська область": "kh", "Донецька область": "dn",
    "Луганська область": "ln", "Дніпропетровська область": "dp",
    "Запорізька область": "zp", "Одеська область": "od",
    "Миколаївська область": "my", "Херсонська область": "krs",
    "м. Київ": "kv-city",
}


def rnd(pt):
    return [round(pt[0], 3), round(pt[1], 3)]


def dedupe(coords):
    out = []
    for c in coords:
        c = rnd(c)
        if not out or c != out[-1]:
            out.append(c)
    if len(out) > 2 and out[0] == out[-1]:
        pass  # замкнений кіль — лишаємо
    return out


def main() -> None:
    req = urllib.request.Request(SRC, headers={"User-Agent": "AGRO.MAGAZ-setup/1.0"})
    data = json.loads(urllib.request.urlopen(req, timeout=90).read().decode("utf-8"))

    features = []
    for f in data["features"]:
        p = f.get("properties", {})
        name_uk = p.get("name:uk") or p.get("name") or ""
        code = CODE_BY_FULL.get(name_uk)
        if not code:
            continue  # немає відповідності → пропускаємо (наприклад, м. Київ окремо)
        geom = f["geometry"]
        if geom["type"] == "Polygon":
            geom = {"type": "Polygon", "coordinates": [dedupe(r) for r in geom["coordinates"]]}
        elif geom["type"] == "MultiPolygon":
            geom = {"type": "MultiPolygon",
                    "coordinates": [[dedupe(r) for r in poly] for poly in geom["coordinates"]]}
        features.append({
            "type": "Feature",
            "properties": {"code": code, "name": name_uk},
            "geometry": geom,
        })

    out = {"type": "FeatureCollection",
           "generator": "scripts/make_oblasts_geojson.py",
           "source": SRC,
           "features": features}
    OUT.write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    size_kb = OUT.stat().st_size // 1024
    print(f"[OK] {OUT}: {len(features)} областей, {size_kb} KB")
    missing = set(CODE_BY_FULL.values()) - {f["properties"]["code"] for f in features}
    if missing:
        print("[WARN] не знайдено полігонів для:", ", ".join(sorted(missing)))


if __name__ == "__main__":
    main()

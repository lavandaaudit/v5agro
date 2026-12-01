#!/usr/bin/env python3
# ==============================================================
# AGRO.MAGAZ — Реальний Sentinel-2 NDVI (Copernicus Data Space Ecosystem)
# --------------------------------------------------------------
# Що робить:
#   1. Автентифікація у CDSE (Keycloak, grant=password, client_id=cdse-public).
#   2. Statistical API (sh.dataspace.copernicus.eu/api/v1/statistical):
#      серія NDVI/NDWI/CIre по 24 областях (по справжніх полігонах
#      data/ukraine.geojson) за 180 днів, крок 10 днів, хмарність
#      відсіюється по SCL-класах на рівні пікселів.
#   3. Process API: PNG-прев'ю NDVI-композиту кожної області
#      (хмари/поза областю → прозорі пікселі).
#   4. Результат: data/ndvi/ndvi_regions.json + data/ndvi/preview_*.png
#      Фронтенд читає JSON і показує РЕАЛЬНІ значення замість довідкових.
#
# Доступ: безкоштовна реєстрація на https://dataspace.copernicus.eu,
# у GitHub Secrets: SENTINEL_CDSE_USERNAME / SENTINEL_CDSE_PASSWORD.
# Без секретів скрипт чесно пишете status=no_credentials і виходить 0.
# Симуляція заборонена: жодних вигаданих NDVI.
# ==============================================================

import io
import json
import os
import sys
import time
import datetime as dt
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data" / "ndvi"
GEO_PATH = ROOT / "data" / "ukraine.geojson"
OUT_JSON = DATA_DIR / "ndvi_regions.json"

DISCOVERY_URL = ("https://identity.dataspace.copernicus.eu"
                 "/auth/realms/CDSE/.well-known/openid-configuration")
SH_API = "https://sh.dataspace.copernicus.eu/api/v1"

SERIES_DAYS = 180      # глибина серії для графіка
INTERVAL_DAYS = 10     # крок агрегації (ревізит S2 = 5 днів → 2 сцени на інтервал)
COMPOSITE_DAYS = 12    # вікно композиту для «поточного» значення
MAX_CLOUD = 65         # фільтр сцен (справжня хмарність режеться по SCL на пікселях)
STATS_RES_M = 500      # дозвіл статистики по областях
ALL_RES_M = 3000       # дозвіл по країні (рамка)
MIN_VALID_PCT = 12.0   # інтервал вважається придатним, якщо ≥12% валідних пікселів

UA_BBOX = [22.15, 44.38, 40.18, 52.38]  # рамка України (для 'all')

REGION_NAMES_UA = {
    "lv": "Львівська", "iv": "Івано-Франківська", "te": "Тернопільська",
    "km": "Хмельницька", "rn": "Рівненська", "vo": "Волинська",
    "zk": "Закарпатська", "cv": "Чернівецька", "kv": "Київська",
    "vn": "Вінницька", "ck": "Черкаська", "kl": "Кіровоградська",
    "pl": "Полтавська", "zh": "Житомирська", "ch": "Чернігівська",
    "su": "Сумська", "kh": "Харківська", "dn": "Донецька",
    "ln": "Луганська", "dp": "Дніпропетровська", "zp": "Запорізька",
    "od": "Одеська", "my": "Миколаївська", "krs": "Херсонська",
}

# --- Evalscript статистики: NDVI/NDWI/CIre + валідність (NaN → піксель виключено) ---
STATS_EVALSCRIPT = r"""
//VERSION=3
function setup() {
  return {
    input: [{ datasource: "S2L2A", bands: ["B03","B04","B05","B08","SCL","dataMask"] }],
    output: [
      { id: "ndvi", bands: 1, sampleType: "FLOAT32" },
      { id: "ndwi", bands: 1, sampleType: "FLOAT32" },
      { id: "cire", bands: 1, sampleType: "FLOAT32" },
      { id: "mask", bands: 1, sampleType: "UINT8" }
    ]
  };
}
function evaluatePixel(s) {
  var ndvi = (s.B08 - s.B04) / (s.B08 + s.B04);
  var ndwi = (s.B03 - s.B08) / (s.B03 + s.B08);
  var cire = Math.min(10, Math.max(0, s.B08 / s.B05 - 1));
  var bad = (s.dataMask !== 1) || [0,1,3,8,9,10,11].indexOf(s.SCL) !== -1;
  if (bad) return { ndvi: [NaN], ndwi: [NaN], cire: [NaN], mask: [0] };
  return { ndvi: [ndvi], ndwi: [ndwi], cire: [cire], mask: [1] };
}
"""

# --- Evalscript прев'ю: NDVI → колірна шкала, хмари/поза областю → прозоро ---
PREVIEW_EVALSCRIPT = r"""
//VERSION=3
function setup() {
  return { input: ["B04","B08","SCL","dataMask"], output: { bands: 4, sampleType: "UINT8" } };
}
function ramp(v) {
  var s = [
    [0.0,  [108,  55,  30]],
    [0.25, [196,  88,  40]],
    [0.45, [224, 172,  62]],
    [0.62, [163, 199,  84]],
    [0.8,  [ 84, 158,  62]],
    [1.0,  [ 28, 112,  45]]
  ];
  for (var i = 0; i < s.length - 1; i++) {
    if (v <= s[i + 1][0]) {
      var t = (v - s[i][0]) / (s[i + 1][0] - s[i][0]);
      return [
        Math.round(s[i][1][0] + t * (s[i + 1][1][0] - s[i][1][0])),
        Math.round(s[i][1][1] + t * (s[i + 1][1][1] - s[i][1][1])),
        Math.round(s[i][1][2] + t * (s[i + 1][1][2] - s[i][1][2]))
      ];
    }
  }
  return [28, 112, 45];
}
function evaluatePixel(s) {
  if (s.dataMask === 0) return [0, 0, 0, 0];
  if ([0,1,3,8,9,10,11].indexOf(s.SCL) !== -1) return [0, 0, 0, 0];
  var ndvi = (s.B08 - s.B04) / (s.B08 + s.B04);
  var c = ramp(Math.max(0, Math.min(1, (ndvi + 0.2) / 1.2)));
  return [c[0], c[1], c[2], 255];
}
"""


def log(msg: str) -> None:
    print(msg, flush=True)


class CdseClient:
    """Токен CDSE (Keycloak) + HTTP-сесія для Sentinel Hub API."""

    def __init__(self, username: str, password: str):
        self.username = username
        self.password = password
        self.token = None
        self.token_expires = 0
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": "AGRO.MAGAZ-ndvi-bot/1.0"})

    def _fetch_token(self) -> None:
        disc = self.session.get(DISCOVERY_URL, timeout=30)
        disc.raise_for_status()
        token_url = disc.json().get("token_endpoint")
        if not token_url:
            raise RuntimeError("OIDC discovery: немає token_endpoint")
        r = self.session.post(token_url, data={
            "grant_type": "password",
            "client_id": "cdse-public",
            "username": self.username,
            "password": self.password,
        }, timeout=30)
        if r.status_code != 200:
            raise RuntimeError(f"CDSE auth {r.status_code}: {r.text[:200]}")
        j = r.json()
        self.token = j.get("access_token")
        self.token_expires = time.time() + int(j.get("expires_in", 3600)) - 120
        if not self.token:
            raise RuntimeError("CDSE auth: порожній access_token")

    def ensure_token(self) -> str:
        if not self.token or time.time() >= self.token_expires:
            self._fetch_token()
        return self.token

    # Стан сервісу для circuit breaker: коли CDSE масово віддає 503
    # (перевантаження), після 2 підряд повністю провалених викликів
    # коротшаємо ретраї для решти регіонів, щоб job не висів 20 хвилин.
    consecutive_failures = 0
    service_degraded = False

    def request(self, method: str, url: str, *, retries: int = 3, **kw) -> requests.Response:
        # Сервіс деградував — не варто витрачати довгі паузи на кожен регіон
        if getattr(self, "service_degraded", False):
            retries = min(retries, 1)
        last_exc = None
        for attempt in range(retries + 1):
            self.session.headers["Authorization"] = f"Bearer {self.ensure_token()}"
            try:
                r = self.session.request(method, url, timeout=180, **kw)
            except requests.RequestException as e:
                last_exc = e
                if attempt < retries:
                    time.sleep(min(3 * (attempt + 1), 10))
                continue
            if 200 <= r.status_code < 300:
                # успіх — сервіс живий, скидаємо деградацію
                self.consecutive_failures = 0
                self.service_degraded = False
                return r
            if r.status_code == 401:
                self.token = None  # токен протух — оновимо і повторимо
                last_exc = RuntimeError(f"401 {r.text[:200]}")
                if attempt < retries:
                    self._fetch_token()
                continue
            if r.status_code in (429, 500, 502, 503, 504) and attempt < retries:
                # CDSE офіційно рекомендує ретраї на 503; пауза 10→25→50с
                # (або з Retry-After, якщо сервер вказав)
                ra = r.headers.get("Retry-After", "")
                delay = int(ra) if ra.isdigit() else (10, 25, 50, 90)[min(attempt, 3)]
                time.sleep(delay)
                continue
            return r
        # всі спроби вичерпано — фіксуємо деградацію сервісу (circuit breaker)
        self.consecutive_failures = getattr(self, "consecutive_failures", 0) + 1
        if self.consecutive_failures >= 2:
            self.service_degraded = True
        raise last_exc or RuntimeError("request failed")


def load_regions() -> dict:
    """code → geometry (Polygon/MultiPolygon) з data/ukraine.geojson."""
    geo = json.loads(GEO_PATH.read_text(encoding="utf-8"))
    regions = {}
    for f in geo.get("features", []):
        code = f.get("properties", {}).get("code")
        if code:
            regions[code] = f["geometry"]
    return regions


def bbox_of(geom: dict) -> list:
    xs, ys = [], []

    def walk(p):
        if isinstance(p[0], (int, float)):
            xs.append(p[0]); ys.append(p[1])
        else:
            for q in p:
                walk(q)

    walk(geom["coordinates"])
    return [min(xs), min(ys), max(xs), max(ys)]


def stats_payload(geometry=None, bbox=None, from_ts=None, to_ts=None, res_m=500) -> dict:
    bounds = {"properties": {"crs": "http://www.opengis.net/def/crs/EPSG/0/4326"}}
    if geometry is not None:
        bounds["geometry"] = geometry
    else:
        bounds["bbox"] = bbox
    return {
        "input": {
            "bounds": bounds,
            "data": [{
                "type": "sentinel-2-l2a",
                "dataFilter": {
                    "timeRange": {"from": from_ts, "to": to_ts},
                    "maxCloudCoverage": MAX_CLOUD,
                    "mosaickingOrder": "leastCC",
                },
            }],
        },
        "aggregation": {
            "timeRange": {"from": from_ts, "to": to_ts},
            "aggregationInterval": {"of": [{"day": INTERVAL_DAYS}]},
            "resx": f"{res_m}m",
            "resy": f"{res_m}m",
            "groupedBy": {"key": "day"},
        },
        "process": {"evalscript": STATS_EVALSCRIPT},
        "calculations": [{"bands": ["ndvi", "ndwi", "cire", "mask"],
                          "percentiles": [10, 50, 90]}],
    }


def parse_intervals(resp_json: dict) -> list[dict]:
    out = []
    data = resp_json.get("data", [])
    for row in data:
        date = (row.get("date") or row.get("interval", {}).get("from") or "")[:10]
        def band_mean(b):
            return row.get(b, {}).get("basicStats", {}).get("mean")
        ndvi = band_mean("ndvi")
        ndwi = band_mean("ndwi")
        cire = band_mean("cire")
        valid = band_mean("mask")
        valid_pct = round((valid or 0) * 100, 1)
        p50 = row.get("ndvi", {}).get("percentiles", {})
        if ndvi is not None:
            out.append({
                "date": date,
                "ndvi": round(ndvi, 3),
                "ndwi": round(ndwi, 3) if ndwi is not None else None,
                "cire": round(cire, 2) if cire is not None else None,
                "valid_pct": valid_pct,
                "ndvi_p10": p50.get("10.0"),
                "ndvi_p50": p50.get("50.0"),
                "ndvi_p90": p50.get("90.0"),
            })
    return out


def fetch_series(cli: CdseClient, region_cfg: dict, to_dt: dt.datetime) -> list[dict]:
    frm = to_dt - dt.timedelta(days=SERIES_DAYS)
    body = stats_payload(
        geometry=region_cfg.get("geometry"),
        bbox=region_cfg.get("bbox"),
        from_ts=frm.isoformat(timespec="seconds").replace("+00:00", "Z"),
        to_ts=to_dt.isoformat(timespec="seconds").replace("+00:00", "Z"),
        res_m=region_cfg["res"],
    )
    r = cli.request("POST", f"{SH_API}/statistical", json=body)
    if r.status_code != 200:
        raise RuntimeError(f"statistical {r.status_code}: {r.text[:200]}")
    return parse_intervals(r.json())


def fetch_composite(cli: CdseClient, region_cfg: dict, to_dt: dt.datetime) -> dict | None:
    frm = to_dt - dt.timedelta(days=COMPOSITE_DAYS)
    body = stats_payload(
        geometry=region_cfg.get("geometry"),
        bbox=region_cfg.get("bbox"),
        from_ts=frm.isoformat(timespec="seconds").replace("+00:00", "Z"),
        to_ts=to_dt.isoformat(timespec="seconds").replace("+00:00", "Z"),
        res_m=region_cfg["res"],
    )
    # один інтервал на все вікно: агрегація по 30 днів = один бакет
    body["aggregation"]["aggregationInterval"] = {"of": [{"day": 30}]}
    r = cli.request("POST", f"{SH_API}/statistical", json=body)
    if r.status_code != 200:
        raise RuntimeError(f"statistical(composite) {r.status_code}: {r.text[:200]}")
    rows = parse_intervals(r.json())
    return rows[-1] if rows else None


def fetch_preview(cli: CdseClient, bbox: list, w: int, h: int, to_dt: dt.datetime) -> bytes | None:
    frm = to_dt - dt.timedelta(days=COMPOSITE_DAYS)
    body = {
        "input": {
            "bounds": {
                "bbox": bbox,
                "properties": {"crs": "http://www.opengis.net/def/crs/EPSG/0/4326"},
            },
            "data": [{
                "type": "sentinel-2-l2a",
                "dataFilter": {
                    "timeRange": {"from": frm.isoformat(timespec="seconds").replace("+00:00", "Z"),
                                  "to": to_dt.isoformat(timespec="seconds").replace("+00:00", "Z")},
                    "maxCloudCoverage": MAX_CLOUD,
                    "mosaickingOrder": "leastCC",
                },
            }],
        },
        "output": {"width": w, "height": h,
                   "responses": [{"identifier": "default", "format": {"type": "image/png"}}]},
        "evalscript": PREVIEW_EVALSCRIPT,
    }
    r = cli.request("POST", f"{SH_API}/process", json=body)
    if r.status_code != 200:
        raise RuntimeError(f"process {r.status_code}: {r.text[:150]}")
    ct = r.headers.get("Content-Type", "")
    if "image" not in ct or len(r.content) < 500:
        raise RuntimeError(f"process: не зображення ({ct}, {len(r.content)} байт)")
    return r.content


def main() -> int:
    now = dt.datetime.now(dt.timezone.utc)
    now_iso = now.isoformat(timespec="seconds")
    result = {
        "updated_at": now_iso,
        "generator": "scripts/ndvi_sentinel.py",
        "source": {
            "name": "Copernicus Data Space Ecosystem · Sentinel-2 L2A",
            "url": "https://dataspace.copernicus.eu",
            "note": "NDVI=(B08-B04)/(B08+B04), хмари відсіяно по SCL; статистика по полігонам областей",
        },
        "window_km_note": "статистика по справжніх межах області",
        "series_days": SERIES_DAYS,
        "interval_days": INTERVAL_DAYS,
        "composite_days": COMPOSITE_DAYS,
        "status": "live",
        "message": "",
        "regions": {},
        "previews": {},
        "errors": [],
    }

    user = os.environ.get("SENTINEL_CDSE_USERNAME", "").strip()
    password = os.environ.get("SENTINEL_CDSE_PASSWORD", "").strip()
    only = [c.strip() for c in os.environ.get("NDVI_REGIONS", "").split(",") if c.strip()]

    DATA_DIR.mkdir(parents=True, exist_ok=True)

    if not GEO_PATH.exists():
        result["status"] = "error"
        result["message"] = "data/ukraine.geojson не знайдено (запустіть scripts/make_oblasts_geojson.py)"
        OUT_JSON.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
        log(result["message"])
        return 0

    regions_geo = load_regions()
    if not regions_geo:
        result["status"] = "error"
        result["message"] = "ukraine.geojson порожній"
        OUT_JSON.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
        return 0

    # --- Без секретів: чесний статус без симуляції ---
    if not user or not password:
        result["status"] = "no_credentials"
        result["message"] = ("Конвеєр Sentinel-2 NDVI встановлено, але не налаштовано доступ "
                             "до Copernicus Data Space Ecosystem. Реальні значення з'являться "
                             "після реєстрації та додавання GitHub Secrets.")
        result["how_to"] = [
            "1. Зареєструйтесь безкоштовно на https://dataspace.copernicus.eu (TиР — e-mail + пароль)",
            "2. GitHub → Settings → Secrets and variables → Actions → New repository secret:",
            "   SENTINEL_CDSE_USERNAME = ваш e-mail, SENTINEL_CDSE_PASSWORD = ваш пароль",
            "3. Actions → 'Update NDVI (Sentinel-2)' → Run workflow — панель стане живою",
        ]
        OUT_JSON.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
        log("[NDVI] секрети SENTINEL_CDSE_* не задані — пишу status=no_credentials, виходжу 0")
        return 0

    cli = CdseClient(user, password)
    try:
        cli.ensure_token()
        log("[NDVI] CDSE токен отримано")
    except Exception as e:
        result["status"] = "error"
        result["message"] = f"CDSE auth failed: {e}"
        result["errors"].append(str(e))
        OUT_JSON.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
        log("[NDVI] " + result["message"])
        return 0

    codes = [c for c in regions_geo if c in REGION_NAMES_UA] or list(regions_geo)
    if only:
        codes = [c for c in codes if c in only]
    to_dt = now - dt.timedelta(days=1)  # запас, щоб свіжі сцени встигли дійти

    ok_cnt = 0
    for code in codes:
        name = REGION_NAMES_UA.get(code, code)
        try:
            geom = regions_geo[code]
            bbox = bbox_of(geom)
            res = ALL_RES_M if code == "all" else STATS_RES_M
            cfg = {"geometry": geom if code != "all" else None,
                   "bbox": UA_BBOX if code == "all" else bbox, "res": res}

            series = fetch_series(cli, cfg, to_dt)
            series = [s for s in series if s["valid_pct"] >= MIN_VALID_PCT]
            comp = fetch_composite(cli, cfg, to_dt)

            # прев'ю: ширина за співвідношенням сторін bbox (висота 200 px)
            w_km = (bbox[2] - bbox[0]) * 111 * 0.75
            h_km = (bbox[3] - bbox[1]) * 111
            h = 200
            w = min(640, max(160, int(h * w_km / max(h_km, 1))))

            png = fetch_preview(cli, bbox, w, h, to_dt)
            png_path = DATA_DIR / f"preview_{code}.png"
            png_path.write_bytes(png)

            entry = {
                "name_ua": name,
                "ndvi": comp["ndvi"] if comp else None,
                "ndwi": comp["ndwi"] if comp else None,
                "cire": comp["cire"] if comp else None,
                "ndvi_p10": comp.get("ndvi_p10") if comp else None,
                "ndvi_p50": comp.get("ndvi_p50") if comp else None,
                "ndvi_p90": comp.get("ndvi_p90") if comp else None,
                "valid_pct": comp["valid_pct"] if comp else 0,
                "composite_to": (now - dt.timedelta(days=COMPOSITE_DAYS)).strftime("%Y-%m-%d"),
                "series_count": len(series),
                "series": series[-18:],
            }
            result["regions"][code] = entry
            result["previews"][code] = f"data/ndvi/preview_{code}.png"
            ok_cnt += 1
            latest = comp["ndvi"] if comp else "—"
            log(f"[NDVI] {code} {name}: NDVI={latest} (валідні {comp['valid_pct'] if comp else 0}%), "
                f"серія {len(series)} точок, preview {w}x{h}")
            time.sleep(0.4)
        except Exception as e:
            result["errors"].append(f"{code}: {e}")
            log(f"[NDVI] {code} {name}: ПОМИЛКА — {e}")

    if ok_cnt == 0:
        result["status"] = "error"
        result["message"] = "Жодної області не оброблено — див. errors"
    elif result["errors"]:
        result["status"] = "partial"
        result["message"] = f"Успішно {ok_cnt}/{len(codes)} областей"
    else:
        result["status"] = "live"
        result["message"] = f"Реальні дані Sentinel-2: {ok_cnt} областей"

    OUT_JSON.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    log(f"[OK] {OUT_JSON} — status={result['status']}, regions={ok_cnt}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

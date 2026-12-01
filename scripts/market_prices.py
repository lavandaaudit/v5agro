#!/usr/bin/env python3
# ==============================================================
# AGRO.MAGAZ — Світові ринки (server-side, для GitHub Actions)
# --------------------------------------------------------------
# Джерела (безкоштовні, без ключів, без CORS-обмежень — бо тягнемо
# з Actions і кладемо готовий JSON у репозиторій):
#   1. World Bank Commodity Price Data ("Pink Sheet", Monthly Prices):
#      пшениця HRW/SRW, кукурудза, соя, соєва/соняшникова/ріпакова
#      олія, ячмінь, добрива (Urea/DAP/KCl), нафта Brent.
#      NOTE: хеш у URL thedocs.worldbank.org змінюється щороку
#      (…-0050012026 → …-0050012027), тому тримаємо список кандидатів
#      + авто-пошук актуального хеша на сторінці commodity-markets.
#   2. НБУ (bank.gov.ua) — офіційний курс USD/EUR/PLN для перерахунку.
# Результат: data/market_prices.json (фронтенд читає без CORS).
# Симуляція заборонена: якщо джерело впало — статус "error" і
# фронтенд чесно показує "дані недоступні".
# ==============================================================

import io
import json
import re
import sys
import datetime as dt
from pathlib import Path

import requests
import openpyxl

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "market_prices.json"
UA = {"User-Agent": "AGRO.MAGAZ-market-bot/1.0 (+https://github.com/lavandaaudit/v5agro)"}
TIMEOUT = 90

# --- Кандидати Pink Sheet (актуальний рік зверху) -----------------
PINK_SHEET_CANDIDATES = [
    "https://thedocs.worldbank.org/en/doc/74e8be41ceb20fa0da750cda2f6b9e4e-0050012026/related/CMO-Historical-Data-Monthly.xlsx",
    "https://thedocs.worldbank.org/en/doc/18675f1d1639c7a34d463f59263ba0a2-0050012025/related/CMO-Historical-Data-Monthly.xlsx",
]
DISCOVERY_PAGE = "https://www.worldbank.org/en/research/commodity-markets"

# --- Що показуємо: id → (назва UA, назва EN, колонка в Pink Sheet) -
COMMODITIES = [
    ("wheat_hrw",  "Пшениця HRW (США)",        "Wheat US HRW",   "Wheat, US HRW"),
    ("wheat_srw",  "Пшениця SRW (США)",        "Wheat US SRW",   "Wheat, US SRW"),
    ("maize",      "Кукурудза",                "Maize",          "Maize"),
    ("soybeans",   "Соєві боби",               "Soybeans",       "Soybeans"),
    ("soy_oil",    "Соєва олія",               "Soybean oil",    "Soybean oil"),
    ("sun_oil",    "Соняшникова олія",         "Sunflower oil",  "Sunflower oil"),
    ("rape_oil",   "Ріпакова олія",            "Rapeseed oil",   "Rapeseed oil"),
    ("barley",     "Ячмінь",                   "Barley",         "Barley"),
    ("urea",       "Карбамід (добриво)",       "Urea",           "Urea"),
    ("dap",        "DAP (добриво)",            "DAP",            "DAP"),
    ("potash",     "Калій хлористий",          "Potassium chloride", "Potassium chloride **"),
    ("brent",      "Нафта Brent (дизель-фактор)", "Brent crude", "Crude oil, Brent"),
]
MONTHS_BACK = 14  # серія для спарклайна


def log(msg: str) -> None:
    print(msg, flush=True)


def fetch_pink_sheet() -> bytes | None:
    """Спершу пробуємо відомі URL, потім авто-пошук хеша на сторінці WB."""
    urls = list(PINK_SHEET_CANDIDATES)
    try:
        page = requests.get(DISCOVERY_PAGE, headers=UA, timeout=40).text
        found = re.findall(
            r"https://thedocs\.worldbank\.org/[^\"'<>]+CMO-Historical-Data-Monthly\.xlsx", page
        )
        for u in reversed(found):  # свіжіші зазвичай далі у списку
            if u not in urls:
                urls.insert(0, u)
        if found:
            log(f"[WB] discovery: знайдено {len(found)} URL(ів) на сторінці")
    except Exception as e:
        log(f"[WB] discovery недоступний ({e}) — йдемо за відомими URL")

    for url in urls:
        for attempt in range(2):
            try:
                # stream + перевірка розміру: thedocs іноді обриває з'єднання,
                # тоді zip виявляється пошкодженим (openpyxl падає на центр. каталозі)
                r = requests.get(url, headers=UA, timeout=TIMEOUT, stream=True)
                if not r.ok:
                    log(f"[WB] miss {url[:90]} → HTTP {r.status_code}")
                    break
                total = int(r.headers.get("Content-Length") or 0)
                chunks = []
                size = 0
                for chunk in r.iter_content(chunk_size=1 << 16):
                    chunks.append(chunk)
                    size += len(chunk)
                content = b"".join(chunks)
                if total and size < total:
                    log(f"[WB] обрив {url[:70]}… {size}/{total} байт — спроба {attempt+1}")
                    continue
                if content[:2] == b"PK":
                    log(f"[WB] OK {url.split('/doc/')[1][:20]}… ({size//1024} KB)")
                    return content
                log(f"[WB] не-xlsx відповідь {url[:70]}… ({size} байт)")
                break
            except Exception as e:
                log(f"[WB] помилка {url[:70]}… → {e}")
    return None


def parse_monthly(xlsx: bytes) -> tuple[dict, str, str]:
    """Повертає {назва колонки: [(YYYY-MM, value)…]}, одиницю, дату оновлення."""
    wb = openpyxl.load_workbook(io.BytesIO(xlsx), read_only=True, data_only=True)
    ws = wb["Monthly Prices"]
    rows = list(ws.iter_rows(values_only=True))

    updated = ""
    for r in rows[:5]:
        if r and isinstance(r[0], str) and r[0].lower().startswith("updated on"):
            updated = r[0].strip()

    names, units = rows[4], rows[5]

    def unit_of(i: int) -> str:
        u = units[i] if i < len(units) and units[i] else ""
        return str(u).strip(" ()") or "USD"

    series: dict[str, list[tuple[str, float]]] = {}
    for r in rows[6:]:
        if not r or not r[0]:
            continue
        m = re.match(r"^(\d{4})M(\d{2})$", str(r[0]).strip())
        if not m:
            continue
        ym = f"{m.group(1)}-{m.group(2)}"
        for i, name in enumerate(names):
            if not name:
                continue
            v = r[i]
            if v is None or v == "…":
                continue
            try:
                fv = float(v)
            except (TypeError, ValueError):
                continue
            series.setdefault(str(name).strip(), []).append((ym, round(fv, 4)))

    # одиниці (беремо з row 5, "…"-останні значення завжди в $)
    units_map = {str(n).strip(): unit_of(i) for i, n in enumerate(names) if n}
    return series, units_map, updated


def pct(a: float, b: float) -> float | None:
    if not a or not b:
        return None
    return round((a - b) / b * 100, 2)


def build_commodities(series, units_map) -> list[dict]:
    out = []

    # Глобально найсвіжіший місяць по всіх серіях (для відсіву знятих серій,
    # наприклад Barley припинили у 2020 — показувати його «свіжим» нечесно)
    all_months = [ym for pts in series.values() for ym, _ in pts]
    global_latest = max(all_months) if all_months else None
    gy, gm = map(int, global_latest.split("-"))
    cutoff = (gy - 1) * 12 + gm  # ~14 місяців від найсвіжішого

    for cid, ua, en, col in COMMODITIES:
        col_names = [c for c in series.keys() if c.lower() == col.lower()]
        if not col_names:
            col_names = [c for c in series if c.lower().startswith(col.lower().split(",")[0]) and col.lower().split()[-1][:4] in c.lower()]
        if not col_names:
            log(f"[WB] колонку не знайдено: {col}")
            continue
        data = sorted(series[col_names[0]])[-MONTHS_BACK:]
        if not data:
            continue
        ly, lm = map(int, data[-1][0].split("-"))
        if ly * 12 + lm < cutoff:
            log(f"[WB] {en}: серію знято (останній місяць {data[-1][0]}) — пропускаю")
            continue
        latest = data[-1]
        prev = data[-2] if len(data) > 1 else None
        yoy = None
        # YoY: точка ~12 місяців тому
        y, m = map(int, latest[0].split("-"))
        prev_y = f"{y-1}-{m:02d}"
        for ym, v in data:
            if ym == prev_y:
                yoy = v
        out.append({
            "id": cid,
            "name_ua": ua,
            "name_en": en,
            "unit": units_map.get(col_names[0], "USD"),
            "source": "World Bank Pink Sheet",
            "month": latest[0],
            "latest": latest[1],
            "prev": prev[1] if prev else None,
            "chg_pct": pct(latest[1], prev[1]) if prev else None,
            "yoy_pct": pct(latest[1], yoy) if yoy else None,
            "series": [{"month": ym, "value": v} for ym, v in data],
        })
        log(f"[WB] {en}: {latest[1]} {units_map.get(col_names[0],'')} ({latest[0]}) MoM {pct(latest[1], prev[1]) if prev else '—'}%")
    return out


def fetch_nbu() -> dict | None:
    try:
        r = requests.get(
            "https://bank.gov.ua/NBUStatService/v1/statdirectory/exchange?json",
            headers=UA, timeout=30,
        )
        r.raise_for_status()
        arr = r.json()
        res = {}
        for item in arr:
            if item.get("cc") in ("USD", "EUR", "PLN"):
                res[item["cc"].lower()] = round(float(item["rate"]), 2)
                res["date"] = item.get("exchangedate", "")
        log(f"[НБУ] USD={res.get('usd')} EUR={res.get('eur')} PLN={res.get('pln')} ({res.get('date')})")
        return res or None
    except Exception as e:
        log(f"[НБУ] помилка: {e}")
        return None


def main() -> int:
    now = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
    result = {
        "updated_at": now,
        "generator": "scripts/market_prices.py",
        "sources": {
            "pink_sheet": {"name": "World Bank Commodity Price Data (Pink Sheet)",
                           "url": "https://www.worldbank.org/en/research/commodity-markets",
                           "status": "ok", "updated": ""},
            "nbu": {"name": "НБУ (bank.gov.ua)", "url": "https://bank.gov.ua/", "status": "ok"},
        },
        "nbu": None,
        "commodities": [],
        "status": "ok",
        "errors": [],
    }

    xlsx = fetch_pink_sheet()
    if xlsx:
        try:
            series, units_map, updated = parse_monthly(xlsx)
            result["sources"]["pink_sheet"]["updated"] = updated
            result["commodities"] = build_commodities(series, units_map)
            if not result["commodities"]:
                result["sources"]["pink_sheet"]["status"] = "error"
                result["errors"].append("Pink Sheet: жодної колонки не розпізнано")
        except Exception as e:
            result["sources"]["pink_sheet"]["status"] = "error"
            result["errors"].append(f"Pink Sheet parse: {e}")
    else:
        result["sources"]["pink_sheet"]["status"] = "error"
        result["errors"].append("Pink Sheet: файл недоступний")

    result["nbu"] = fetch_nbu()
    if not result["nbu"]:
        result["sources"]["nbu"]["status"] = "error"
        result["errors"].append("НБУ: API недоступний")

    if result["errors"]:
        result["status"] = "partial" if (result["commodities"] or result["nbu"]) else "error"

    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    log(f"[OK] {OUT} — {len(result['commodities'])} товарів, status={result['status']}")
    return 0 if result["status"] != "error" else 2


if __name__ == "__main__":
    sys.exit(main())

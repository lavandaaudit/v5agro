#!/usr/bin/env python3
# ==============================================================
# AGRO.MAGAZ — Офіційні погодні попередження MeteoAlarm
# --------------------------------------------------------------
# Джерело: офіційний ATOM/CAP-фід MeteoAlarm (EUMETNET) для України:
#   https://feeds.meteoalarm.org/feeds/meteoalarm-legacy-atom-ukraine
# Ліцензія: CC BY 4.0 (+ умови MeteoAlarm) — вказуємо джерело у фронті.
# CORS: браузер не може читати фід напряму, тому тягнемо з GitHub
# Actions і кладемо готовий data/weather_alerts.json у репозиторій.
# Симуляція заборонена: фід недоступний → status=error, фронтенд
# чесно пише «дані недоступні», жодних вигаданих попереджень.
# ==============================================================

import json
import sys
import datetime as dt
from pathlib import Path
import xml.etree.ElementTree as ET

import requests

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "weather_alerts.json"

FEED_URL = "https://feeds.meteoalarm.org/feeds/meteoalarm-legacy-atom-ukraine"
UA = {"User-Agent": "AGRO.MAGAZ-alerts-bot/1.0 (+https://github.com/lavandaaudit/v5agro)"}
TIMEOUT = 60

NS = {
    "atom": "http://www.w3.org/2005/Atom",
    "cap": "urn:oasis:names:tc:emergency:cap:1.2",
}

# Офіційна шкала MeteoAlarm: Minor → Moderate → Severe → Extreme
SEVERITY = {
    "Minor":    {"color": "#f7e26b", "label_ua": "I рівень · жовтий",      "hint_ua": "Будьте уважні: погодні умови можуть ускладнити польові роботи"},
    "Moderate": {"color": "#f5c400", "label_ua": "I рівень · жовтий",      "hint_ua": "Будьте обережні: можливі пошкодження посівів та інфраструктури"},
    "Severe":   {"color": "#f59e0b", "label_ua": "II рівень · оранжевий",  "hint_ua": "Будьте готові: суттєвий ризик для врожаю, споруд і логістики"},
    "Extreme":  {"color": "#d40000", "label_ua": "III рівень · червоний",  "hint_ua": "Вживайте заходів: небезпека для життя та критичних активів"},
}

# Типовні типи подій MeteoAlarm → українська
EVENT_MAP = [
    ("wave",        "Хвилювання моря"),
    ("sea level",   "Нагінні явища / рівень моря"),
    ("wind",        "Пориви вітру"),
    ("rain",        "Зливи / рясні опади"),
    ("snow",        "Сніг / ожеледиця"),
    ("ice",         "Ожеледиця / ожеледь"),
    ("thunderstorm", "Гроза"),
    ("flood",       "Повінь / паводок"),
    ("fog",         "Туман"),
    ("heat",        "Спека"),
    ("high temperature", "Спека"),
    ("low temperature",  "Заморозки / холод"),
    ("frost",       "Заморозки"),
    ("cold",        "Холод"),
    ("fire",        "Пожежна небезпека"),
    ("forestfire",  "Пожежна небезпека"),
    ("coastal",     "Небезпечні явища на узбережжі"),
    ("avalanche",   "Лавини"),
    ("storm surge", "Нагінні явища"),
    ("air quality", "Якість повітря"),
]

# Англійські назви областей/міст у фіді MeteoAlarm → українська
AREA_UA = {
    "kyiv": "Київщина", "chernihiv": "Чернігівщина", "sumy": "Сумщина",
    "poltava": "Полтавщина", "kharkiv": "Харківщина", "luhansk": "Луганщина",
    "donetsk": "Донеччина", "zaporizhzhia": "Запоріжжя", "dnipro": "Дніпропетровщина",
    "dnipropetrovsk": "Дніпропетровщина", "kerkasy": "Черкащина", "cherkasy": "Черкащина",
    "kropyvnytskyi": "Кіровоградщина", "kirovohrad": "Кіровоградщина",
    "mykolaiv": "Миколаївщина", "odesa": "Одещина", "odessa": "Одещина",
    "kherson": "Херсонщина", "vinnytsia": "Вінниччина", "zhytomyr": "Житомирщина",
    "lviv": "Львівщина", "ternopil": "Тернопільщина", "khmelnytskyi": "Хмельниччина",
    "rivne": "Рівненщина", "volyn": "Волинь", "lutsk": "Волинь",
    "zakarpattia": "Закарпаття", "ivano-frankivsk": "Прикарпаття",
    "chernivtsi": "Буковина", "crimea": "Крим", "crimean": "Крим",
    "sea of azov": "Азовське море", "black sea": "Чорне море",
    "azov sea": "Азовське море",
}

MARINE_KEYS = ("sea", "estuary", "delta", "gulf", "ports", "island", "open sea")


def translate_event(event_en: str) -> str:
    low = event_en.lower()
    for key, ua in EVENT_MAP:
        if key in low:
            return ua
    return event_en


def translate_area(area_en: str) -> str:
    low = area_en.strip().lower()
    for key, ua in AREA_UA.items():
        if key in low:
            return ua
    if any(k in low for k in MARINE_KEYS):
        return "Морські зони (фід MeteoAlarm)"
    return area_en.strip()


def parse_feed(xml_text: str) -> list[dict]:
    root = ET.fromstring(xml_text)
    out, seen = [], set()
    now = dt.datetime.now(dt.timezone.utc)

    for entry in root.findall("atom:entry", NS):
        g = lambda tag: entry.findtext(f"cap:{tag}", default="", namespaces=NS)
        ident = g("identifier") or entry.findtext("atom:id", default="", namespaces=NS)
        if not ident or ident in seen:
            continue

        status = g("status") or "Actual"
        if status.strip().lower() not in ("actual", ""):
            continue  # Exercise/Test/Draft не показуємо

        severity = g("severity").strip() or "Moderate"
        sev = SEVERITY.get(severity) or SEVERITY["Moderate"]

        area_desc = g("areaDesc").strip()
        areas = [a.strip() for a in area_desc.split(",") if a.strip()]
        if not areas:
            continue
        area_ua = translate_area(areas[0])
        if len(areas) > 1 and translate_area(areas[0]).startswith("Морські"):
            area_ua = "Морські зони"

        def to_iso(s: str) -> str | None:
            s = s.strip()
            if not s:
                return None
            try:
                return dt.datetime.fromisoformat(s).astimezone(dt.timezone.utc).isoformat(timespec="seconds")
            except ValueError:
                return s

        # Прострочені попередження з фіду не показуємо (фід збережає
        # щойно завершені записи — вони вже не активні)
        exp_raw = g("expires").strip()
        if exp_raw:
            try:
                if dt.datetime.fromisoformat(exp_raw) < now:
                    continue
            except ValueError:
                pass

        out.append({
            "id": ident,
            "event_en": g("event").strip() or "Weather warning",
            "event_ua": translate_event(g("event")),
            "severity": severity,
            "level_ua": sev["label_ua"],
            "color": sev["color"],
            "hint_ua": sev["hint_ua"],
            "area_en": area_desc,
            "area_ua": area_ua,
            "areas_count": len(areas),
            "effective": to_iso(g("effective")),
            "expires": to_iso(g("expires")),
            "certainty": g("certainty") or "",
            "urgency": g("urgency") or "",
            "link": (entry.findtext("atom:link", default="", namespaces=NS) or "").strip(),
        })
        seen.add(ident)

    order = {"Extreme": 0, "Severe": 1, "Moderate": 2, "Minor": 3}
    out.sort(key=lambda w: (order.get(w["severity"], 9), w["effective"] or ""))
    return out


def main() -> int:
    now = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
    result = {
        "updated_at": now,
        "generator": "scripts/weather_alerts.py",
        "source": {
            "name": "MeteoAlarm (EUMETNET) · офіційний CAP-фід України",
            "url": FEED_URL,
            "license": "CC BY 4.0 / MeteoAlarm Terms",
        },
        "count": 0,
        "max_severity": None,
        "warnings": [],
        "status": "ok",
        "errors": [],
    }

    try:
        r = requests.get(FEED_URL, headers=UA, timeout=TIMEOUT)
        r.raise_for_status()
        warnings = parse_feed(r.text)
        result["warnings"] = warnings
        result["count"] = len(warnings)
        if warnings:
            result["max_severity"] = warnings[0]["severity"]
        print(f"[MeteoAlarm] активних попереджень: {len(warnings)}")
        for w in warnings[:6]:
            print(f"  - {w['severity']:8s} {w['event_ua']:28s} {w['area_ua']} до {w['expires']}")
    except Exception as e:
        result["status"] = "error"
        result["errors"].append(str(e))
        print(f"[MeteoAlarm] ПОМИЛКА: {e}", file=sys.stderr)

    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"[OK] {OUT} (status={result['status']})")
    return 0 if result["status"] == "ok" else 2


if __name__ == "__main__":
    sys.exit(main())

# AGRO.MAGAZ v4.9 — Світові ринки · MeteoAlarm · Реальний Sentinel-2 NDVI

Це оновлення додає три нові панелі даних і виправляє «відставання» сайту на годину.
Усі дані — **тільки реальні, з офіційних джерел**, без симуляцій. Дані готуються
GitHub Actions і зберігаються JSON-файлами у репозиторії (браузер читає без CORS).

---

## 1. Що нове

| Панель | Джерело | Оновлення |
|---|---|---|
| 💹 Світові агро-ринки (зерно, олії, добрива, нафта + курс НБУ) | World Bank Pink Sheet (CMO-Historical-Data-Monthly.xlsx) + bank.gov.ua | Щогодини |
| 🚨 MeteoAlarm — офіційні погодні попередження України | CAP-фід EUMETNET/MeteoAlarm (Укргідрометцентр) | Щогодини |
| 🛰️ Реальний Sentinel-2 NDVI по 24 областях | Copernicus Data Space Ecosystem (Statistical + Process API) | Щодня о 04:20 UTC |
| 🗺️ Карта областей тепер з локального GeoJSON (`data/ukraine.geojson`) — швидше і без залежності від стороннього raw-файлу | — | статичний |

## 2. Фікс «сайт відстає на годину» (важливо!)

У попередній версії (v3) `deploy-pages` був окремим job'ом, а `actions/checkout`
без `ref` брав коміт-тригер (для schedule — стан main **до** коміту парсера).
Тому сайт щоразу отримував снапшот минулої години.

**У v4 деплой виконується в тому ж job'і з робочої директорії** (rsync) —
публікується рівно те, що щойно закомічено. Проблема stale-checkout
принципово неможлива.

## 3. Які файли замінити (всі — в корені репозиторію)

```
app.js                                    ← замінити (cache-buster + нові модулі)
index.html                                ← замінити (+2 панелі, NDVI-пілюля)
index.css                                 ← замінити (стилі нових панелей)
requirements.txt                          ← замінити (+requests, +openpyxl)
.github/workflows/update-news.yml         ← замінити (v4: один job дані+деплой)
.github/workflows/update-ndvi.yml         ← ДОДАТИ (щоденний NDVI-конвеєр)
scripts/market_prices.py                  ← ДОДАТИ
scripts/weather_alerts.py                 ← ДОДАТИ
scripts/ndvi_sentinel.py                  ← ДОДАТИ
scripts/make_oblasts_geojson.py           ← ДОДАТИ (регенерація data/ukraine.geojson)
data/market_prices.json                   ← ДОДАТИ (готові свіжі дані, Action підмінить)
data/weather_alerts.json                  ← ДОДАТИ (готові свіжі дані)
data/ndvi/ndvi_regions.json               ← ДОДАТИ (статус no_credentials до увімкнення CDSE)
data/ukraine.geojson                      ← ДОДАТИ (24 полігони областей, 302 KB)
```

Найпростіший спосіб: скопіювати вміст архіву в корінь репо поверх файлів і
закомітити в `main` (GitHub Desktop або веб-інтерфейс «Add files via upload»
підтримує папки).

## 4. Увімкнення реального Sentinel-2 NDVI (один раз, ~3 хвилини)

1. Зареєструйтесь безкоштовно на **https://dataspace.copernicus.eu**
   (Copernicus Data Space Ecosystem — потрібні лише e-mail і пароль).
2. GitHub → репозиторій → **Settings → Secrets and variables → Actions →
   New repository secret** (два рази):
   - `SENTINEL_CDSE_USERNAME` — e-mail реєстрації
   - `SENTINEL_CDSE_PASSWORD` — пароль
3. **Actions → «🛰️ Update NDVI (Sentinel-2)» → Run workflow → Run**.
   Через ~5 хвилин панель NDVI стане живою (пілюля в банері лабораторії
   стане зеленою «SENTINEL-2 NDVI LIVE»). Далі оновлюється щодня автоматично.

До увімкнення секретів сайт чесно показує інструкцію налаштування —
жодних вигаданих значень NDVI не буде.

## 5. Як перевірити, що все працює

1. Після коміту в main відкрийте вкладку **Actions**:
   - «📰 Agro News Refresh» — має завершитись успіхом, у джобі будуть кроки
     «💹 World market prices» та «🚨 MeteoAlarm official warnings», і в тому ж
     запуску — «🚀 Deploy to GitHub Pages».
2. Відкрийте сайт, оновіть із скиданням кешу (Ctrl+Shift+R):
   - тікер зверху показує ціни World Bank (пшениця, кукурудза, соя…);
   - панель «СВІТОВІ АГРО-РИНКИ» — 12 карток зі спарклайнами;
   - панель «METEOALARM» — активні попередження (або «0 — ЯСНО»);
   - пілюля «🛰️ NDVI SENTINEL-2» у банері лабораторії.
3. Клік по області на карті → дашборд: розділ «Супутниковий моніторинг»
   покаже «РЕАЛЬНИЙ Sentinel-2 L2A · Copernicus CDSE» + спарклайн динаміки
   NDVI за 180 днів (після увімкнення CDSE).

## 6. Технічні деталі

- NDVI рахується по **справжніх полігонах областей** (OpenStreetMap, data/ukraine.geojson),
  хмари відсіюються по класах SCL на рівні пікселів; серія — 10-денні інтервали за 180 днів.
- Прев'ю NDVI-карт — PNG-композити Process API (хмари й зона поза областю — прозорі).
- World Bank: щороку змінюється хеш у URL Pink Sheet — скрипт автоматично
  шукає актуальний URL на сторінці https://www.worldbank.org/en/research/commodity-markets
  і має резервні кандидати (2026/2025). Якщо WB змінить формат — статус стане
  «partial» і панель покаже «дані недоступні» (чесно, без фейків).
- MeteoAlarm: прострочені попередження відфільтровуються на рівні скрипта.
- Якщо джерело тимчасово впало — фронтенд показує «дані недоступні»,
  інші панелі продовжують працювати.

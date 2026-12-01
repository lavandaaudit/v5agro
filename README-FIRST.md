# 🔧 ДОДАЙТЕ 2 ФАЙЛИ — і все запрацює

Діагностика від 2026-12-01 12:06 UTC показала: ви завантажили в репозиторій
**усі** файли оновлення v4.9, крім двох workflow-файлів у прихованій папці
`.github/workflows/` (файлові менеджери зазвичай ховають крапкові папки,
тому вони не потрапили у «Add files via upload»).

Без них зараз на сайті:
- новини на живому сайті відстають на годину (10:35 проти 11:42 у репозиторії);
- панель цін не оновлюється автоматично;
- MeteoAlarm не оновлюється автоматично;
- NDVI-конвеєр взагалі не запускається.

---

## Що зробити (2 хвилини)

### Файл 1 — update-news.yml

1. Відкрийте https://github.com/lavandaaudit/v5agro
2. **Add file → Create new file**
3. У полі імені введіть шлях разом із папками:
   `.github/workflows/update-news.yml`
   (GitHub сам створить `.github/` і `workflows/`, коли введете `/`)
4. Вставте увесь вміст файлу **update-news.yml** з цього архіву
   (5860 байт, v4 — у шапці буде «v4 (2026-12-01): ДВА ВАЖЛИВІ ЗМІНИ»)
5. **Commit changes → Commit directly to the main branch**

> Увага: файл із такою назвою вже існує ( стара версія v3). Створення нового
> файлу за цим шляхом замінить його — так і треба. Або простіше: відкрийте
> наявний `.github/workflows/update-news.yml` у репозиторії, натисніть
> олівець (Edit), виділіть усе, вставте новий вміст, закомітьте.

### Файл 2 — update-ndvi.yml (новий)

1. Знову **Add file → Create new file**
2. Шлях: `.github/workflows/update-ndvi.yml`
3. Вставте вміст файлу **update-ndvi.yml** (4436 байт)
4. **Commit changes → Commit directly to the main branch**

---

## Після коміту — перевірка (2 хвилини)

1. **Actions → «📰 Agro News Refresh»** — має запуститися автоматично
   (push-тригер). В одному job'і будуть кроки:
   💹 World market prices → 🚨 MeteoAlarm → 🛰️-немає (це інший workflow) →
   коміт «📰 news: hourly refresh …» → 🚀 Deploy to GitHub Pages.
   Дочекайтеся зеленої галочки (~2–3 хв).
2. Оновіть сайт із Ctrl+Shift+R → новини більше не відстають,
   панель цін має свіжий `updated_at`.

---

## CDSE-секрети (для реального NDVI)

NDVI-workflow з'явиться лише після Файлу 2. Далі:

1. Зареєструйтеся на https://dataspace.copernicus.eu (безкоштовно, e-mail + пароль).
2. Репозиторій → **Settings → Secrets and variables → Actions → New repository secret** (двічі):
   - `SENTINEL_CDSE_USERNAME` — e-mail реєстрації
   - `SENTINEL_CDSE_PASSWORD` — пароль
3. **Actions → «🛰️ Update NDVI (Sentinel-2)» → Run workflow → Run.**
4. Через ~5 хв у логах кроку NDVI має бути `[NDVI] CDSE токен отримано`,
   а панель на сайті — «SENTINEL-2 NDVI LIVE».
   Далі оновлюється щодня автоматично о 04:20 UTC.

Без секретів сайт чесно показує «дані недоступні / no_credentials» —
фейкових значень не буде.

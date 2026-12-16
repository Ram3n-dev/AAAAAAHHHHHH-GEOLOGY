# GeoLens

GeoLens – веб-прототип для оценки перспективности участков при поиске золота на Енисейском кряже. Геолог может сравнить участки на карте и посмотреть, какие признаки повлияли на оценку выбранной ячейки.

## Возможности прототипа

- Интерактивная карта с масштабированием, перемещением и цветовой шкалой перспективности.
- Два переключаемых слоя – «Карта перспективности» и «Месторождения».
- Оценка выбранной ячейки и вклады признаков для WoE и XGBoost.
- Список 11 известных месторождений с названиями и координатами.
- Выгрузка оценок ячеек в CSV и формирование DOCX на странице «Отчёты» после настройки провайдера.

Оценка от 0 до 1 показывает относительное положение ячейки в рейтинге территории. Тестовая площадь ограничена 58,5–60,6° с. ш. и 92,3–95,0° в. д. Расчётная сетка – 1 × 1 км, UTM 46N (EPSG:32646).

## Запуск

### Docker Compose

Из корня репозитория запустите:

```sh
docker compose up --build -d
```

Откройте [127.0.0.1:8081](http://127.0.0.1:8081). Nginx отдаёт сборку React и проксирует `/api` в FastAPI. Порт интерфейса можно задать переменной `GEOLENS_PORT`.

Модель WoE и данные территории входят в образ. Для XGBoost сборка подхватывает локальные `data/processed/xgb_model.joblib` и `data/processed/xgb_model_meta.json`, если они есть на момент сборки. После [обучения модели](docs/run_xgboost.md) повторите `docker compose up --build -d`.

Docker-версия хранит историю отчётов и настройки провайдера в томе `reports`. Данные сохраняются при пересборке и после `docker compose down`. Для провайдера, запущенного на компьютере с Docker Desktop, укажите в Base URL доступный контейнеру хост `host.docker.internal` и путь API, например `http://host.docker.internal:11434/v1`.

### Локальная разработка

Из корня репозитория установите зависимости и запустите API:

```sh
python -m pip install -r backend/FastApiBackend/requirements.txt
python -m uvicorn main:app --app-dir backend/FastApiBackend --host 127.0.0.1 --port 8000
```

Для React-интерфейса в отдельном терминале:

```sh
npm --prefix frontend ci
npm run dev
```

Интерфейс доступен по адресу [127.0.0.1:3000](http://127.0.0.1:3000). WoE поставляется с репозиторием. Для XGBoost один раз выполните [обучение из конфига](docs/run_xgboost.md) и перезапустите API.

На странице «Отчёты» сохраните адрес и имя модели провайдера. Проверка отправляет короткий запрос на `chat/completions`, используя введённые параметры. Для локального API ключ можно оставить пустым. Сохранённые настройки и DOCX находятся в серверном файле `backend/FastApiBackend/reports.sqlite3`. Переменная `GEOLENS_REPORT_DB` задаёт другой путь. Сервис рассчитан на локальный запуск без авторизации.

## Методы оценки

| Метод | Доступность | Как строится оценка |
|---|---|---|
| WoE, веса доказательств | Доступен сразу после запуска | Суммирует веса признаков для ячейки |
| XGBoost | Доступен после локального обучения | Ранжирует ячейки и объясняет оценку через TreeSHAP |
| Совместная оценка | Доступна вместе с XGBoost | Объединяет ранги WoE и XGBoost |

Одна доступная модель после первого запуска – ожидаемое поведение. Чтобы включить XGBoost и совместную оценку, выполните [инструкцию по обучению](docs/run_xgboost.md), затем повторите `docker compose up --build -d`.

Для формирования DOCX укажите Base URL и имя модели на странице «Отчёты». Для локального провайдера на компьютере с Docker Desktop используйте адрес, доступный из контейнера, например `http://host.docker.internal:11434/v1`.

## Данные и источники

Рабочая таблица [`features_table_geo.csv`](data/processed/features_table_geo.csv) входит в репозиторий. В ней 35 694 ячейки и 13 столбцов, включая шесть признаков модели.

| Данные | Признак | Источник |
|---|---|---|
| Рельеф | Высота `elevation` | [AWS Terrain Tiles (Skadi)](https://registry.opendata.aws/terrain-tiles/), мозаика `srtm_mosaic.tif` |
| Магнитное поле | `magnetic` | [NOAA NCEI, EMAG2 v3](https://www.ncei.noaa.gov/products/earth-magnetic-model-anomaly-grid-2/download-data), вариант Upward Continued |
| Гравитационное поле | `gravity` | [BGI, WGM2012](https://bgi.obs-mip.fr/data-products/outils/wgm2012-visualizationextraction/), Complete spherical Bouguer anomaly |
| Геологические карты | Группа пород, расстояния до разломов и контактов | GeoKniga, листы [O-46](https://www.geokniga.org/maps/8030) и [P-46](https://www.geokniga.org/maps/8041) |
| Известные месторождения | Названия, координаты и метки | Подборка команды, правила отбора описаны в [решении Р-010](docs/decisions.md) |
| Картографическая подложка | Отображение карты | [OpenStreetMap](https://www.openstreetmap.org/copyright) и Esri |

## Воспроизведение таблицы признаков

Для пересборки получите у команды архивы `geolens_TK01_TK03_files.zip` и `geolens_raw_rasters.zip`. Работайте в отдельной папке. В первом архиве находятся скрипты, исходные данные месторождений, справочник литологии и растр `wgm2012_bouguer.tif`. Из второго архива распакуйте `emag2_upcont.tif` и `srtm_mosaic.tif` в `data/raw/rasters/`.

1. Сохраните копию исходного `data/processed/features_table_geo.csv` для сравнения и уберите его из папки результатов.
2. Установите зависимости. Из корня распакованного комплекта выполните в PowerShell:

   ```powershell
   python -m pip install rasterio pyproj pandas numpy shapely pyshp requests matplotlib

   @'
   from scripts.prepare_rasters import RAW_DIR, OUT_DIR, align_to_grid

   rasters = {
       "srtm_mosaic.tif": "srtm_utm46_1km.tif",
       "emag2_upcont.tif": "emag2_utm46_1km.tif",
       "wgm2012_bouguer.tif": "wgm2012_bouguer_utm46_1km.tif",
   }

   for source, target in rasters.items():
       align_to_grid(RAW_DIR / source, OUT_DIR / target)
   '@ | python -
   ```

3. Запустите полный пересчёт:

   ```sh
   python scripts/build_features_table.py
   ```

   Скрипт скачает карты O-46 и P-46. Если ZIP-файлы карт уже скачаны, поместите `o-46cm.zip` и `p-46cm.zip` в `data/raw/geology/downloads/` и добавьте флаг `--no-download`.

4. Проверьте `data/processed/features_table_geo.csv`. В контрольном прогоне получено 35 694 строки, 13 столбцов и шесть пересчитанных признаков. Зафиксировано расхождение в разметке: пересобранная таблица содержит 9 положительных ячеек, рабочая – 11. Правило радиуса 500 м пропускает точки Олимпиады и Доброго.

## Структура и документация

| Путь | Содержимое |
|---|---|
| `frontend/` | Интерфейс React, карта Leaflet |
| `backend/FastApiBackend/` | API FastAPI и формирование отчётов |
| `backend/src/`, `backend/scripts/`, `backend/notebooks/` | Модели, обучение и эксперименты |
| `data/processed/`, `configs/` | Рабочая таблица, файлы моделей и конфигурации |
| `docs/` | Документация проекта |

[Требования](docs/requirements.md) · [Варианты использования](docs/usecase.md) · [Тест-план](docs/test_plan.md) · [Критерии приёмки](docs/acceptance.md) · [Журнал решений](docs/decisions.md)

## Команда

| Участник | Роль |
|---|---|
| Жалсапова Билигма | Руководитель проекта, системный аналитик |
| Тюменцев Роман | Инженер данных, бэкенд |
| Гарц Анна | ML-инженер, бэкенд |
| Малюкова Алика | Фронтенд, UX/UI |
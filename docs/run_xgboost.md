# Запуск GeoLens с XGBoost + SHAP

Бэкенд показывает две модели: **WoE** (основная, всегда доступна) и **XGBoost + SHAP**. Если файла XGBoost нет или он не открывается, бэкенд работает на WoE.

## 1. Установка зависимостей
```
pip install -e ".[ml]"
pip install -r backend/FastApiBackend/requirements.txt
```
Первая команда ставит пакет `geolens` и `xgboost`, вторая - `fastapi`, `uvicorn`, `httpx` и остальное для бэкенда.
Проверка: `python -c "import geolens, xgboost; print(xgboost.__version__)"` не должна выдавать ошибку.

## 2. Обучение XGBoost
```
python backend/scripts/train_serving_xgb.py configs/serving_xgb.json
```
Скрипт сначала честно проверяет модель на отложенных пространственных блоках, затем обучает её на всей таблице.

Создаются файлы `data/processed/xgb_model.joblib` и `data/processed/xgb_model_meta.json`. Параметры и seed лежат в `configs/serving_xgb.json`: при тех же версиях библиотек результат повторяется.
`xgb_model_meta.json` лежит в гите и перезаписывается при каждом обучении. Не коммитьте его, пока не меняли параметры намеренно.

После этого модель должна стать доступной.
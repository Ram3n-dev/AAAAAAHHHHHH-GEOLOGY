FROM python:3.13-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    MPLCONFIGDIR=/tmp/matplotlib

WORKDIR /app

RUN apt-get update \
    && apt-get install -y --no-install-recommends libgomp1 \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --system --uid 10001 --no-create-home --shell /usr/sbin/nologin geolens \
    && install -d -o geolens /var/lib/geolens

COPY backend/FastApiBackend/requirements.txt ./requirements.txt
RUN if [ "$(uname -m)" = "x86_64" ]; then \
      sed -i 's/^xgboost[[:space:]]*$/xgboost-cpu/' requirements.txt; \
    fi \
    && python -m pip install --no-cache-dir -r requirements.txt

COPY backend/FastApiBackend/ ./backend/FastApiBackend/
COPY backend/src/ ./backend/src/
COPY data/processed/ ./data/processed/

USER geolens
EXPOSE 8000

CMD ["python", "-m", "uvicorn", "main:app", "--app-dir", "backend/FastApiBackend", "--host", "0.0.0.0", "--port", "8000"]

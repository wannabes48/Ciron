FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends libjpeg62-turbo zlib1g postgresql-client \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install -r requirements.txt

COPY . .
RUN useradd --create-home --uid 1000 ciron && mkdir -p /app/media /app/staticfiles && chown -R ciron /app
USER ciron

EXPOSE 8000
# HTTP + WebSockets on one ASGI server. Workers: 2 × CPU cores is a good start.
CMD ["sh", "-c", "python manage.py migrate --noinput && python manage.py collectstatic --noinput && \
     gunicorn config.asgi:application -k uvicorn.workers.UvicornWorker -b 0.0.0.0:8000 \
     --workers ${WEB_WORKERS:-3} --timeout 60 --access-logfile -"]

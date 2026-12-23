# Trackwise Tax Consultant UAE – production image (used by docker-compose.yml)
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app
RUN useradd --create-home --uid 10001 app

COPY requirements.txt .
RUN pip install -r requirements.txt

COPY --chown=app:app . .
# Static files are baked into the image; the dummy values exist only for this build step.
RUN DEBUG=False USE_SQLITE=True SECRET_KEY=build-only-not-secret python manage.py collectstatic --noinput \
    && mkdir -p /data/media && chown -R app:app /data /app/staticfiles \
    && chmod +x deploy/*.sh

USER app
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --retries=3 \
  CMD ["python", "deploy/healthcheck.py"]
CMD ["deploy/start_web.sh"]

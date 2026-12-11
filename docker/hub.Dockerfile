FROM python:3.12-slim

WORKDIR /app
COPY pyproject.toml README.md LICENSE NOTICE ./
COPY src ./src
COPY plugins ./plugins

RUN pip install --no-cache-dir .

ENV STUDIO_HUB_HOST=0.0.0.0 \
    STUDIO_HUB_PORT=7860 \
    STUDIO_PLUGINS_DIR=/app/plugins \
    STUDIO_DATA_DIR=/data

VOLUME ["/data"]
EXPOSE 7860

CMD ["studio", "hub", "--host", "0.0.0.0", "--port", "7860", "--no-local-worker"]

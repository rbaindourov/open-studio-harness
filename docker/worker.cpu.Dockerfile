FROM python:3.12-slim

WORKDIR /app
COPY pyproject.toml README.md LICENSE NOTICE ./
COPY src ./src
COPY plugins ./plugins

RUN pip install --no-cache-dir .

ENV STUDIO_PLUGINS_DIR=/app/plugins \
    STUDIO_DATA_DIR=/worker-data

VOLUME ["/worker-data"]

ENTRYPOINT ["studio", "worker"]
CMD ["doctor"]

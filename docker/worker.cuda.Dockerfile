FROM nvidia/cuda:12.6.0-runtime-ubuntu24.04

RUN apt-get update && apt-get install -y --no-install-recommends \
      python3.12 python3.12-venv python3-pip git libgl1 libglib2.0-0 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY pyproject.toml README.md LICENSE NOTICE ./
COPY src ./src
COPY plugins ./plugins

RUN python3.12 -m pip install --no-cache-dir --break-system-packages . \
    && python3.12 -m pip install --no-cache-dir --break-system-packages torch diffusers transformers safetensors accelerate

ENV STUDIO_PLUGINS_DIR=/app/plugins \
    STUDIO_DATA_DIR=/worker-data

VOLUME ["/worker-data"]

ENTRYPOINT ["studio", "worker"]
CMD ["doctor"]

# Debian-based Python image: OpenCV only ships glibc (manylinux) wheels, no musl/Alpine wheels.
FROM python:3.13-slim

ARG BUILD_VERSION
ARG BUILD_ARCH
LABEL \
  io.hass.version="${BUILD_VERSION}" \
  io.hass.type="app" \
  io.hass.arch="aarch64|amd64"

ENV PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
COPY requirements.txt /tmp/requirements.txt
RUN pip install -r /tmp/requirements.txt && rm /tmp/requirements.txt

COPY app /app
WORKDIR /app
CMD ["python3", "-u", "/app/main.py"]

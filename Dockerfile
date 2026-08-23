FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app
COPY pyproject.toml README.md ./
COPY jtt808_server ./jtt808_server
COPY jtt808_simulator ./jtt808_simulator
RUN groupadd --system jtt808 \
    && useradd --system --gid jtt808 --home-dir /nonexistent --shell /usr/sbin/nologin jtt808 \
    && mkdir -p /app/data /app/config /app/certs \
    && chown -R jtt808:jtt808 /app/data

USER jtt808
EXPOSE 6807 6808 9108
ENTRYPOINT ["python", "-m", "jtt808_server"]

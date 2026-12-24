# Two images from one file:
#   docker build --target lite -t acs:lite .    HTTP layers only, no browser (small)
#   docker build -t acs .                       everything (browsers, Camoufox)
# Run with the port bound to this machine only. The REST API has no authentication:
#   docker run -p 127.0.0.1:8900:8900 acs

FROM python:3.11-slim AS lite
WORKDIR /app
ENV PYTHONUNBUFFERED=1 ACS_HOME=/app PIP_DEFAULT_TIMEOUT=120 PIP_RETRIES=10
COPY pyproject.toml requirements.lock README.md LICENSE ./
COPY acs ./acs
COPY config.yaml .env.example ./
COPY extension ./extension
RUN pip install --no-cache-dir -c requirements.lock .
RUN useradd --create-home --uid 10001 acs && mkdir -p data logs && chown -R acs /app
USER acs
EXPOSE 8900
HEALTHCHECK --interval=30s --timeout=20s CMD python -c "import urllib.request;urllib.request.urlopen('http://127.0.0.1:8900/health')"
CMD ["python", "-m", "uvicorn", "acs.server:app", "--host", "0.0.0.0", "--port", "8900"]

FROM lite AS full
USER root
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg git ca-certificates \
    && rm -rf /var/lib/apt/lists/*
RUN pip install --no-cache-dir -r requirements.lock
ENV PLAYWRIGHT_BROWSERS_PATH=/opt/browsers
RUN python -m playwright install --with-deps chromium firefox && python -m patchright install chromium \
    && chmod -R a+rX /opt/browsers
# the fingerprint model lives in site-packages, so root installs it; the browser itself goes to the acs home
RUN python -m fpgen fetch && chown -R acs /usr/local/lib/python3.11/site-packages/fpgen
RUN chown -R acs /app
USER acs
RUN python -m camoufox fetch

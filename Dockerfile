FROM python:3.11-slim

WORKDIR /app

# System deps for playwright and other layers
RUN apt-get update && apt-get install -y --no-install-recommends \
    curl wget git ca-certificates ffmpeg \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

RUN python -m playwright install-deps chromium firefox

COPY . .
# Browsers, camoufox, layer check: same one-step setup as a local install
RUN python -m acs.install

EXPOSE 8900

CMD ["python", "-m", "uvicorn", "acs.server:app", "--host", "0.0.0.0", "--port", "8900"]

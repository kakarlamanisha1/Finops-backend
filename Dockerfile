# STAGE 1: Builder
# Pinning to 'bookworm' ensures we use the stable Debian mirror
FROM python:3.10-slim-bookworm AS builder

WORKDIR /app

# Install minimal build dependencies
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    libpq-dev \
    && rm -rf /var/lib/apt/lists/*

# Cache dependencies
COPY requirements.txt .
RUN pip install --no-cache-dir --prefix=/install -r requirements.txt

# STAGE 2: Runner
FROM python:3.10-slim-bookworm

WORKDIR /app

# Install only the runtime libraries needed
RUN apt-get update && apt-get install -y --no-install-recommends \
    libpq5 \
    && rm -rf /var/lib/apt/lists/*

# Copy installed packages from the builder
COPY --from=builder /install /usr/local

# Copy the app code
COPY . .

RUN mkdir -p data/uploads data/attachments data/temp_images

ENV PYTHONUNBUFFERED=1
ENV PYTHONDONTWRITEBYTECODE=1

EXPOSE 8000

# Start with 1 worker as requested
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]

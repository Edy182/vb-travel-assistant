# ─────────────────────────────────────────────────────────────────────────
# Voyage backend — Flask + Playwright (TravelInn scraper)
# ─────────────────────────────────────────────────────────────────────────
#
# We use Microsoft's official playwright/python image as the base because
# it ships with Python + Chromium + every system library Chromium needs
# (libnss3, libnspr4, libdbus, libxkb, fonts, etc) already installed and
# verified. Trying to install Playwright + Chromium on a vanilla
# python:slim image is fragile (network errors, missing deps, slow apt
# installs). Microsoft maintains this image specifically for this use case.
#
# IMPORTANT: the playwright python package version pinned in
# requirements.txt MUST match the image tag below (1.47.0). If you bump
# one, bump the other.
FROM mcr.microsoft.com/playwright/python:v1.47.0-jammy

# Skip Playwright's automatic browser download at pip-install time. The
# base image already has Chromium installed in the standard location.
ENV PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD=1
ENV PYTHONUNBUFFERED=1
ENV PIP_NO_CACHE_DIR=1

WORKDIR /app

# Install Python deps first so Docker can cache this layer when only
# application code changes.
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Now copy the rest of the application.
COPY . .

# Railway sets $PORT at runtime. Bind gunicorn to it.
ENV PORT=8080
EXPOSE 8080

# Single sync worker (matches the previous Procfile setup). The
# scraper runs in background threads spawned from the request handler,
# so we don't need multiple workers for the WhatsApp webhook flow.
CMD ["sh", "-c", "gunicorn app:app --bind 0.0.0.0:$PORT --timeout 120"]

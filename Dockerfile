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

# Make sure start.sh is executable even when git on Windows didn't
# preserve the +x bit on commit.
RUN chmod +x /app/start.sh

# Railway sets $PORT at runtime; start.sh defaults to 8080 if unset.
EXPOSE 8080

# ENTRYPOINT (not CMD) so Railway can't override the command. Even if
# something else tries to pass a custom start command, it would only
# replace CMD (which is empty) and become args to ENTRYPOINT — and
# start.sh ignores its args. This is the failsafe.
ENTRYPOINT ["/app/start.sh"]

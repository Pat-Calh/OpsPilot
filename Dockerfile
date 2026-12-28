# Build the React dashboard. Copy dependency files first so source edits can reuse npm ci.
FROM node:22-bookworm-slim AS frontend
WORKDIR /build
COPY frontend/package*.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

# Package the Python server and browser assets. The collector runs separately.
FROM python:3.15-slim
WORKDIR /app
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 OPSPILOT_DB=/app/data/opspilot.sqlite3
COPY backend/requirements.txt ./backend/requirements.txt
# Install only verified runtime wheels. No collector, test transport or local builds.
RUN python -m pip install --no-cache-dir --require-hashes --only-binary=:all: -r backend/requirements.txt \
    && python -m pip check \
    && useradd --create-home --uid 10001 opspilot \
    && mkdir -p /app/data && chown opspilot:opspilot /app/data
COPY backend/ ./backend/
COPY --from=frontend /build/dist ./frontend/dist
# Run without root privileges. The data directory above is writable for SQLite.
USER opspilot
EXPOSE 8000
# Listen inside the container. Use the README loopback mapping to keep the demo local.
CMD ["python","-m","uvicorn","backend.main:app","--host","0.0.0.0","--port","8000"]

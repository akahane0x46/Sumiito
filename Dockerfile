FROM node:22-bookworm-slim AS frontend
WORKDIR /app/frontend
COPY frontend/package*.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

FROM python:3.12-slim-bookworm AS dev
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PYTHONUTF8=1
WORKDIR /app
COPY pyproject.toml README.md LICENSE ./
COPY sumiito/ ./sumiito/
RUN pip install --no-cache-dir -e ".[test]"
COPY --from=frontend /app/sumiito/static/ ./sumiito/static/
COPY tests/ ./tests/
RUN useradd --create-home developer && chown developer /app
USER developer
CMD ["python", "-m", "pytest", "-q"]

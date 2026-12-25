FROM node:22-bookworm-slim AS ui
WORKDIR /ui
COPY frontend/package*.json ./
RUN npm ci --no-audit --omit=dev
COPY frontend/ ./
RUN npm run build

FROM python:3.14-slim-bookworm
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MALLOC_ARENA_MAX=2
WORKDIR /app
COPY requirements.lock .
# Skip offline research, ML and test tools on the small service.
RUN grep -Eiv '^(xgboost|scikit-learn|pytest|pytest-asyncio|ruff|pygments|httpx2|httpcore2|iniconfig|pluggy|narwhals|joblib|threadpoolctl)==' requirements.lock > runtime.txt && pip install --no-cache-dir -r runtime.txt && pip check
COPY backend/ backend/
COPY scripts/ scripts/
COPY --from=ui /ui/dist frontend/dist
RUN mkdir /watch data reports && chown 10001:10001 /watch data reports
USER 10001:10001
RUN python -m scripts.oracle_smoke
EXPOSE 8000
CMD ["python","-m","scripts.northflank"]

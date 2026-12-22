FROM node:20-slim AS web
WORKDIR /src/web
COPY web/package.json web/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY web/ ./
COPY data/public ../data/public
RUN npm run build

FROM python:3.11-slim
WORKDIR /app
COPY server/requirements.txt server/requirements.txt
RUN pip install --no-cache-dir -r server/requirements.txt
COPY server/app server/app
COPY ml/ifety_ml ml/ifety_ml
COPY artifacts/public artifacts/public
COPY web/src/data web/src/data
COPY --from=web /src/web/dist web/dist
RUN useradd -m app && mkdir -p server/var && chown app server/var
USER app
EXPOSE 8020
HEALTHCHECK CMD python -c "import urllib.request as u; u.urlopen('http://127.0.0.1:8020/api/health')"
CMD ["python", "-m", "uvicorn", "app.main:app", "--app-dir", "server", "--host", "0.0.0.0", "--port", "8020", "--no-access-log"]

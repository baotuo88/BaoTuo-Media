# Build frontend
FROM node:22-alpine AS frontend
WORKDIR /web
COPY frontend/package*.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

# Standalone frontend. The unprivileged server listens on 8080.
FROM nginxinc/nginx-unprivileged:stable-alpine AS gateway
COPY --from=frontend /web/dist/ /var/www/html/
COPY deploy/nginx.conf /etc/nginx/conf.d/default.conf

FROM postgres:16-bookworm AS pgtools
RUN mkdir -p /opt/pg16/bin /opt/pg16/lib && cp /usr/lib/postgresql/16/bin/pg_dump /usr/lib/postgresql/16/bin/pg_restore /opt/pg16/bin/ && \
    ldd /opt/pg16/bin/* | awk '/=> \/.* \(/ {print $3}' | sort -u | while read -r lib; do cp -L "$lib" /opt/pg16/lib/; done

FROM python:3.12-slim-bookworm AS base
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
RUN groupadd -g 10001 baotuo && useradd -r -u 10001 -g baotuo baotuo && install -d -m 0700 -o baotuo -g baotuo /data/media /data/backups /data/drills
COPY backend/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir --require-hashes -r requirements.txt
COPY backend/app/ ./backend/app/
COPY backend/alembic/ ./backend/alembic/
COPY backend/alembic.ini ./backend/
COPY deploy/start.sh /start.sh
RUN chmod +x /start.sh
WORKDIR /app/backend
USER 10001:10001

FROM base AS maintenance
COPY --from=pgtools /opt/pg16 /opt/pg16
ENV PG16_BIN=/opt/pg16/bin
# Scope PG client libraries to the client process, not Python or the web service.
ENV BT_PG_LIB=/opt/pg16/lib
RUN LD_LIBRARY_PATH=$BT_PG_LIB $PG16_BIN/pg_dump --version && LD_LIBRARY_PATH=$BT_PG_LIB $PG16_BIN/pg_restore --version
ENTRYPOINT ["python","-m","app.bootstrap","run","python","-m","app.maintenance"]

FROM base AS runtime
EXPOSE 8000
CMD ["python","-m","app.bootstrap","run","/start.sh"]

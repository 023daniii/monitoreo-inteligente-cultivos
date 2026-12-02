FROM pgvector/pgvector:0.8.2-pg17-bookworm

# Carpetas de los tablespaces y del log (WAL). En compose.yaml cada una se monta como un volumen aparte;
# al crearse, el volumen toma este dueño (postgres), que CREATE TABLESPACE necesita.
RUN mkdir -p /var/lib/postgresql/tablespaces/ts_maestros \
             /var/lib/postgresql/tablespaces/ts_transaccional \
             /var/lib/postgresql/tablespaces/ts_fotos \
             /var/lib/postgresql/tablespaces/ts_indices \
             /var/lib/postgresql/wal \
 && chown -R postgres:postgres /var/lib/postgresql/tablespaces /var/lib/postgresql/wal \
 && chmod 700 /var/lib/postgresql/tablespaces/* /var/lib/postgresql/wal

# 00 crea los tablespaces y la base, y luego carga los archivos de base/ dentro de ella.
COPY --chmod=644 00_base_de_datos.sql /docker-entrypoint-initdb.d/
COPY --chmod=644 01_esquema.sql 02_catalogos.sql 03_datos_demo.sql /docker-entrypoint-initdb.d/base/
RUN chmod 755 /docker-entrypoint-initdb.d/base

# Scripts para revisar la base: docker compose exec db psql -U invernadero -d monitoreo_inteligente_cultivos -f /scripts/...
COPY --chmod=644 distribucion.sql pruebas.sql /scripts/
RUN chmod 755 /scripts

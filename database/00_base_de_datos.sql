-- Creación de la base por script. Equivale al CREATE DATABASE ... ON PRIMARY ... LOG ON de SQL Server:
--   pg_default        ≈ PRIMARY      → solo el catálogo interno de PostgreSQL.
--   4 tablespaces     ≈ filegroups   → cada uno en su propio volumen de Docker (en producción, su propio disco).
--   WAL (log)         ≈ archivo .ldf → en otro volumen (POSTGRES_INITDB_WALDIR en compose.yaml).
-- Docker lo ejecuta una sola vez, la primera vez que arranca, conectado a la base "postgres".
\set ON_ERROR_STOP on
\getenv base BASE_DATOS
\if :{?base}
\else
    \set base monitoreo_inteligente_cultivos
\endif

-- 1. Tablespaces: dónde se guarda cada grupo de tablas (cada carpeta es un volumen aparte).
CREATE TABLESPACE ts_maestros LOCATION '/var/lib/postgresql/tablespaces/ts_maestros';
CREATE TABLESPACE ts_transaccional LOCATION '/var/lib/postgresql/tablespaces/ts_transaccional'
    WITH (random_page_cost = 1.1, effective_io_concurrency = 200);  -- se declara como disco rápido (SSD)
CREATE TABLESPACE ts_fotos LOCATION '/var/lib/postgresql/tablespaces/ts_fotos';
CREATE TABLESPACE ts_indices LOCATION '/var/lib/postgresql/tablespaces/ts_indices'
    WITH (random_page_cost = 1.1, effective_io_concurrency = 200);  -- se declara como disco rápido (SSD)

COMMENT ON TABLESPACE ts_maestros IS 'Datos maestros que cambian poco: terreno, invernadero, catalogo, cultivo, regla, sensor';
COMMENT ON TABLESPACE ts_transaccional IS 'Datos que crecen cada hora: medicion, alerta';
COMMENT ON TABLESPACE ts_fotos IS 'Memoria visual: registro_fotografico con vectores de 512 valores';
COMMENT ON TABLESPACE ts_indices IS 'Todos los índices, incluidas las claves primarias y únicas';

-- 2. Crecimiento del log (WAL). PostgreSQL no tiene SIZE/MAXSIZE/FILEGROWTH por archivo como SQL Server:
--    las tablas crecen solas y lo que se calibra es el log.
--    min_wal_size: espacio de log que se conserva y reutiliza (≈ tamaño inicial).
--    max_wal_size: al acercarse a 2 GB se fuerza un checkpoint para que el log no siga creciendo.
ALTER SYSTEM SET min_wal_size = '256MB';
ALTER SYSTEM SET max_wal_size = '2GB';

-- 3. La base. template0 permite elegir la collation: español de Ecuador (ICU), así la ñ se ordena entre n y o.
--    TABLESPACE pg_default: ahí queda solo el catálogo interno; cada tabla dice en 01_esquema.sql a dónde va.
CREATE DATABASE :"base"
    TEMPLATE template0
    ENCODING 'UTF8'
    LOCALE_PROVIDER icu
    ICU_LOCALE 'es-EC'
    TABLESPACE pg_default;

-- 4. Estructura, catálogos y datos de demostración dentro de la base nueva.
\connect :"base"
\ir base/01_esquema.sql
\ir base/02_catalogos.sql
\ir base/03_datos_demo.sql

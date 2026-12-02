-- Muestra cómo está distribuida la base: tablespaces, qué tabla e índice hay en cada uno y el log (WAL).
-- docker compose exec db psql -U invernadero -d monitoreo_inteligente_cultivos -f /scripts/distribucion.sql
\pset footer off

\echo '== Base de datos =='
SELECT current_database() AS base,
       d.datlocprovider = 'i' AS collation_icu,
       d.datlocale AS collation,
       pg_size_pretty(pg_database_size(current_database())) AS tamano
FROM pg_database AS d
WHERE d.datname = current_database();

\echo '== Tablespaces (equivalen a los filegroups) =='
SELECT t.spcname AS tablespace,
       coalesce(nullif(pg_tablespace_location(t.oid), ''), 'carpeta de datos (PGDATA)') AS ubicacion,
       pg_size_pretty(pg_tablespace_size(t.oid)) AS tamano,
       coalesce(array_to_string(t.spcoptions, ', '), '') AS opciones,
       coalesce(shobj_description(t.oid, 'pg_tablespace'), '') AS contenido
FROM pg_tablespace AS t
WHERE t.spcname <> 'pg_global'
ORDER BY t.spcname;

\echo '== Qué tabla e índice hay en cada tablespace =='
SELECT coalesce(t.spcname, 'pg_default') AS tablespace,
       CASE c.relkind WHEN 'r' THEN 'tabla' ELSE 'índice' END AS tipo,
       c.relname AS objeto,
       CASE WHEN c.relkind = 'i' THEN i.indrelid::regclass::text ELSE '' END AS de_la_tabla,
       -- La tabla sin sus índices (esos están en ts_indices).
       pg_size_pretty(CASE c.relkind WHEN 'r' THEN pg_table_size(c.oid) ELSE pg_relation_size(c.oid) END) AS tamano
FROM pg_class AS c
LEFT JOIN pg_tablespace AS t ON t.oid = c.reltablespace
LEFT JOIN pg_index AS i ON i.indexrelid = c.oid
WHERE c.relnamespace = 'public'::regnamespace AND c.relkind IN ('r', 'i')
ORDER BY 1, 2 DESC, 4, 3;

\echo '== Log (WAL): límites y tamaño actual =='
SELECT name AS parametro, setting || coalesce(' ' || unit, '') AS valor
FROM pg_settings
WHERE name IN ('min_wal_size', 'max_wal_size')
ORDER BY name;
SELECT pg_size_pretty(sum(size)) AS tamano_wal, count(*) AS archivos FROM pg_ls_waldir();

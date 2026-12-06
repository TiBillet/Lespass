-- Empreinte des donnees d'une base Lespass, pour comparer avant et apres la montee de Postgres
-- / Fingerprint of a Lespass database, to compare before and after the Postgres upgrade
--
-- LOCALISATION : scripts/montee_postgres_17/empreinte.sql
-- Lance par scripts/montee_postgres_17/montee.sh (etapes 4 et 9), avec psql, en lecture seule.
-- Spec : TECH_DOC/SESSIONS/POSTGRES/SPEC.md, section 7.
--
-- La sortie a une ligne par objet. On compare la sortie « avant » et la sortie « apres »
-- avec diff : elles doivent etre identiques.
-- Elle ne contient que des noms de schemas et de tables, des nombres et des hash md5 :
-- aucune donnee personnelle.
--
-- Les schemas systeme (pg_catalog, information_schema, pg_toast*, pg_temp*) sont exclus :
-- leur contenu change entre deux versions de Postgres, le diff ne serait jamais vide.
-- / System schemas are excluded: their content differs between Postgres versions.

\set ON_ERROR_STOP on
\pset format unaligned
\pset tuples_only on
\pset pager off

-- Les dates et les nombres a virgule sont ecrits en texte dans l'empreinte. On fixe leur
-- format, pour qu'il soit le meme sur les deux serveurs, quel que soit leur reglage.
-- / Fix the text format of dates and floats, identical on both servers.
SET TimeZone = 'UTC';
SET DateStyle = 'ISO, YMD';
SET IntervalStyle = 'postgres';
SET extra_float_digits = 1;
SET bytea_output = 'hex';


-- 1. Une ligne par table : nombre de lignes, et empreinte du contenu.
-- L'empreinte ne depend pas de l'ordre des lignes : on calcule le md5 de chaque ligne, on
-- trie ces md5, on les colle bout a bout, puis on prend le md5 du tout.
-- Une requete par table (\gexec, chacune dans sa propre transaction) : une seule
-- transaction sur 71 000 tables poserait 71 000 verrous d'un coup.
-- / One line per table: row count and an order-independent md5 of the content.
SELECT format(
    'SELECT %L || '' lignes='' || count(*) || '' md5='' || '
    'coalesce(md5(string_agg(md5_de_la_ligne, '''' ORDER BY md5_de_la_ligne COLLATE "C")), ''aucune'') '
    'FROM (SELECT md5(ligne::text) AS md5_de_la_ligne FROM %I.%I AS ligne) AS lignes_de_la_table',
    'table ' || schema_de_la_table.nspname || '.' || table_a_compter.relname,
    schema_de_la_table.nspname,
    table_a_compter.relname
)
FROM pg_class AS table_a_compter
JOIN pg_namespace AS schema_de_la_table ON schema_de_la_table.oid = table_a_compter.relnamespace
WHERE table_a_compter.relkind = 'r'
  AND schema_de_la_table.nspname NOT LIKE 'pg\_%'
  AND schema_de_la_table.nspname <> 'information_schema'
ORDER BY schema_de_la_table.nspname COLLATE "C", table_a_compter.relname COLLATE "C"
\gexec


-- 2. Une ligne par sequence : sa derniere valeur. Une sequence mal restauree ferait creer
-- deux fois le meme identifiant.
-- / One line per sequence: its last value.
SELECT 'sequence ' || schemaname || '.' || sequencename
    || ' last_value=' || coalesce(last_value::text, 'jamais_appelee')
FROM pg_sequences
WHERE schemaname NOT LIKE 'pg\_%'
  AND schemaname <> 'information_schema'
ORDER BY schemaname COLLATE "C", sequencename COLLATE "C";


-- 3. Une ligne par schema : le nombre de chaque sorte d'objet.
-- Les contraintes comptees sont celles qui existent en 13 comme en 17 : cle primaire,
-- unicite, cle etrangere, verification, exclusion.
-- / One line per schema: how many objects of each kind.
SELECT 'schema ' || schema_a_compter.nspname
    || ' tables=' || (SELECT count(*) FROM pg_class AS objet
                      WHERE objet.relnamespace = schema_a_compter.oid AND objet.relkind = 'r')
    || ' index=' || (SELECT count(*) FROM pg_class AS objet
                     WHERE objet.relnamespace = schema_a_compter.oid AND objet.relkind = 'i')
    || ' sequences=' || (SELECT count(*) FROM pg_class AS objet
                         WHERE objet.relnamespace = schema_a_compter.oid AND objet.relkind = 'S')
    || ' vues=' || (SELECT count(*) FROM pg_class AS objet
                    WHERE objet.relnamespace = schema_a_compter.oid AND objet.relkind IN ('v', 'm'))
    || ' contraintes=' || (SELECT count(*) FROM pg_constraint AS contrainte
                           WHERE contrainte.connamespace = schema_a_compter.oid
                             AND contrainte.contype IN ('p', 'u', 'f', 'c', 'x'))
    || ' declencheurs=' || (SELECT count(*) FROM pg_trigger AS declencheur
                            JOIN pg_class AS objet ON objet.oid = declencheur.tgrelid
                            WHERE objet.relnamespace = schema_a_compter.oid
                              AND NOT declencheur.tgisinternal)
    || ' fonctions=' || (SELECT count(*) FROM pg_proc AS fonction
                         WHERE fonction.pronamespace = schema_a_compter.oid)
FROM pg_namespace AS schema_a_compter
WHERE schema_a_compter.nspname NOT LIKE 'pg\_%'
  AND schema_a_compter.nspname <> 'information_schema'
ORDER BY schema_a_compter.nspname COLLATE "C";

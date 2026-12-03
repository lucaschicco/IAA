#!/bin/sh
# Borra un documento ingerido y todo lo que cuelga de él, para dejar la demo limpia (no hay borrado en la web).
# Uso, en /opt/iaa:  sh deploy/borrar_documento.sh demo-palmeras circular-corte-de-agua-las-palmeras.pdf
set -eu
CONSORCIO=$1; ARCHIVO=$2
. /root/dc.sh
$C exec -T postgres psql -U consorcio -d consorcio -v ON_ERROR_STOP=1 -v c="$CONSORCIO" -v a="$ARCHIVO" <<'SQL'
BEGIN;
CREATE TEMP TABLE borrar AS SELECT id FROM documentos WHERE consorcio_id = :'c' AND nombre_archivo = :'a';
SELECT count(*) AS documentos_a_borrar FROM borrar;
DELETE FROM datos_sensibles WHERE documento_id IN (SELECT id FROM borrar);
DELETE FROM liquidacion_gastos WHERE documento_id IN (SELECT id FROM borrar);
DELETE FROM liquidacion_rubros WHERE documento_id IN (SELECT id FROM borrar);
DELETE FROM liquidacion_unidades WHERE documento_id IN (SELECT id FROM borrar);
DELETE FROM direcciones WHERE documento_id IN (SELECT id FROM borrar);
DELETE FROM eventos WHERE documento_id IN (SELECT id FROM borrar);
DELETE FROM liquidaciones WHERE documento_id IN (SELECT id FROM borrar);
DELETE FROM llamadas_modelo WHERE documento_id IN (SELECT id FROM borrar);
DELETE FROM montos WHERE documento_id IN (SELECT id FROM borrar);
DELETE FROM organizaciones WHERE documento_id IN (SELECT id FROM borrar);
DELETE FROM paginas WHERE documento_id IN (SELECT id FROM borrar);
DELETE FROM personas WHERE documento_id IN (SELECT id FROM borrar);
DELETE FROM secciones WHERE documento_id IN (SELECT id FROM borrar);
DELETE FROM unidades WHERE documento_id IN (SELECT id FROM borrar);
DELETE FROM documentos WHERE id IN (SELECT id FROM borrar);
COMMIT;
SQL

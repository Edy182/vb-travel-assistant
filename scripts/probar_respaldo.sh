#!/usr/bin/env bash
# Prueba que un respaldo de la base se puede restaurar: lo desencripta y lo restaura en una base DESECHABLE (un contenedor de Docker que se borra al terminar),
# y cuenta lo que hay. Nunca toca producción ni ninguna base real.
#
#   bash scripts/probar_respaldo.sh ~/Descargas/staff-bot-20261017T080042Z.dump.gpg
#
# Necesita: gpg (solo si el archivo es .gpg), Docker. La frase de paso la pide gpg y la escribes tú; este script no la guarda ni la imprime.
# Imprime solo conteos (tablas y filas de unas pocas tablas), ningún dato de personas.
set -euo pipefail
export MSYS_NO_PATHCONV=1   # Git Bash en Windows convierte /rutas del contenedor en rutas de Windows

archivo="${1:?uso: bash scripts/probar_respaldo.sh <archivo .dump.gpg>}"
[ -f "$archivo" ] || { echo "no existe: $archivo" >&2; exit 1; }
carpeta="$(mktemp -d)"
contenedor="respaldo-prueba-$$"
limpiar() { docker rm -f "$contenedor" >/dev/null 2>&1 || true; rm -rf "$carpeta"; }
trap limpiar EXIT

case "$archivo" in
  *.gpg)
    echo "1/4 Desencriptando (gpg te pide la frase de paso)..."
    gpg --decrypt --output "$carpeta/restaurar.dump" "$archivo"
    ;;
  *)
    echo "1/4 El archivo no está encriptado (.gpg): se usa tal cual."
    cp "$archivo" "$carpeta/restaurar.dump"
    ;;
esac
echo "    listo para restaurar: $(wc -c < "$carpeta/restaurar.dump") bytes"

echo "2/4 Levantando un Postgres 18 desechable..."
docker run -d --rm --name "$contenedor" -e POSTGRES_PASSWORD=prueba postgres:18 >/dev/null
until docker exec "$contenedor" pg_isready -U postgres >/dev/null 2>&1; do sleep 1; done
sleep 2

echo "3/4 Restaurando en una base vacía..."
docker cp "$(cygpath -w "$carpeta/restaurar.dump" 2>/dev/null || echo "$carpeta/restaurar.dump")" "$contenedor:/restaurar.dump"   # cygpath: la ruta de Windows que entiende docker.exe
docker exec "$contenedor" createdb -U postgres restauracion
docker exec "$contenedor" psql -U postgres -q -c "CREATE ROLE staff_bot_reader NOLOGIN"   # el respaldo da permisos a este rol (schema.py, _create_reader_role): debe existir para restaurar sin errores
if docker exec "$contenedor" pg_restore --no-owner -U postgres -d restauracion /restaurar.dump; then
  echo "    pg_restore terminó sin errores"
else
  echo "FALLÓ: pg_restore no pudo restaurar este respaldo." >&2
  exit 1
fi

echo "4/4 Qué trae:"
consulta() { docker exec "$contenedor" psql -U postgres -d restauracion -At -c "$1"; }
echo "    tablas:        $(consulta "SELECT count(*) FROM information_schema.tables WHERE table_schema = 'public'")"
for tabla in tenants vendedores clients operations suppliers payments vendedor_numeros; do
  if [ "$(consulta "SELECT to_regclass('public.$tabla') IS NOT NULL")" = "t" ]; then
    echo "    $tabla: $(consulta "SELECT count(*) FROM $tabla")"
  else
    echo "    $tabla: (no existe en este respaldo)"
  fi
done
echo "Listo: el respaldo se puede restaurar si los conteos se parecen a los de producción. El contenedor y los archivos temporales se borran al salir."

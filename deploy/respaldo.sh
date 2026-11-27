#!/usr/bin/env bash
set -euo pipefail
umask 077

: "${PGSERVICE:?Define el servicio libpq de respaldo}"
app=${TALLER_APP_DIR:-/srv/taller}
respaldos=${TALLER_BACKUP_DIR:-/var/backups/taller}
mkdir -p -- "$respaldos"
marca=$(date -u +%Y%m%dT%H%M%SZ)
temporal=$(mktemp -d "$respaldos/.taller-$marca.XXXXXXXX")
trap 'rm -rf -- "$temporal"' EXIT

pg_dump --format=custom --file="$temporal/db.dump"
pg_restore --list "$temporal/db.dump" >/dev/null
if [[ -d "$app/media" ]]; then
    tar -C "$app" -czf "$temporal/media.tar.gz" media
else
    tar -czf "$temporal/media.tar.gz" --files-from /dev/null
fi
tar -tzf "$temporal/media.tar.gz" >/dev/null
mv -T -- "$temporal" "$respaldos/${temporal##*/.}"
trap - EXIT

find "$respaldos" -mindepth 1 -maxdepth 1 -type d \
    -name 'taller-????????T??????Z.????????' -mmin +43200 -exec rm -rf -- {} +

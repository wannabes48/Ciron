#!/bin/sh
# Dump the whole Ciron database (all shops) and keep 14 days of copies.
set -eu
stamp=$(date +%Y%m%d_%H%M)
pg_dump -h db -U ciron -d ciron -Fc -f "/backups/ciron_${stamp}.dump"
find /backups -name 'ciron_*.dump' -mtime +14 -delete
echo "backup ciron_${stamp}.dump done"
# Restore: pg_restore -h db -U ciron -d ciron --clean --if-exists /backups/ciron_<stamp>.dump

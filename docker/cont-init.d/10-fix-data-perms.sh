#!/command/with-contenv sh
set -eu

DATA_DIR="/var/www/html/data"
OPDS_CACHE_DIR="${DATA_DIR}/opds-cache"
THUMB_DIR="/var/www/html/thumb"
RUNTIME_UID="${PUID:-33}"
RUNTIME_GID="${PGID:-33}"

mkdir -p "${DATA_DIR}" "${OPDS_CACHE_DIR}" "${THUMB_DIR}"

# Ensure runtime services can write sqlite/log files using the requested
# container uid/gid instead of hardcoded www-data (33:33).
chown -R "${RUNTIME_UID}:${RUNTIME_GID}" "${DATA_DIR}" "${THUMB_DIR}" || true
chmod 0711 "${DATA_DIR}"
chmod 0700 "${OPDS_CACHE_DIR}"

# sqlite side files may be created later; fix common existing artifacts on boot.
find "${DATA_DIR}" -maxdepth 1 -type f -exec chmod 0600 {} +
find "${OPDS_CACHE_DIR}" -type f -exec chmod 0600 {} +

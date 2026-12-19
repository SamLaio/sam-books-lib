#!/bin/sh
# Run against a locally built image only. No host mounts, published ports or real accounts.
set -eu
docker run --rm -i --network none --memory=256m --pids-limit=100 --cpus=2 \
  --mount type=volume,target=/var/www/html/data \
  -e PUID=1077 -e PGID=1088 -e AUTH_USERNAME=fixture \
  -e AUTH_PASSWORD=Fixture-only-pass123 \
  -e SQLITE_INDEX_PATH=data/library_index.sqlite -e BOOKSLIB_X_ACCEL_REDIRECT=1 \
  --entrypoint sh "${1:?Specify the image to check}" -se <<'TEST'
cd /var/www/html
test ! -f config.env
test ! -f config.docker.env
php -v | head -n 1
nginx -t
# Simulate an existing installation with files created under the old modes.
mkdir -p data/opds-cache
touch data/opds-auth.log data/auth.key.legacy data/opds-cache/example.xml
chmod 0666 data/opds-auth.log data/auth.key.legacy data/opds-cache/example.xml
bookslib-entrypoint &
base=http://127.0.0.1
curl -fs --retry 8 --retry-delay 1 --retry-connrefused "$base/favicon.ico" -o /dev/null
check() {
  expected=$1
  path=$2
  shift 2
  code=$(curl -sS --max-time 10 -o /tmp/response -w '%{http_code}' "$@" "$base/$path")
  if [ "$code" != "$expected" ]; then
    echo "Expected $expected, got $code for $path" >&2
    exit 1
  fi
}
mode() {
  actual=$(stat -c '%a:%u:%g' "$2")
  if [ "$actual" != "$1:1077:1088" ]; then
    echo "Wrong permissions for $2 ($actual)" >&2
    exit 1
  fi
}
runtime() {
  # Simulate the environment exported by the entrypoint to crond.
  (umask 077 && AUTH_ENABLED=1 CALIBRE_LIBRARY_PATH=/books su-exec 1077:1088 "$@")
}
check 302 ''
check 200 login.php
check 401 opds
echo 'SITE_TITLE="Test library"' >config.env
for path in config.env data/auth_settings.sqlite data/auth.key.legacy data/opds-cache/example.xml src/LibraryIndex.php views/layout.php composer.lock init_runtime.php __bookslib_internal/books/test.cbz; do
  check 404 "$path"
done
check 200 assets/vendor/pdfjs/pdf.min.mjs
check 200 assets/js/reader.js
check 200 assets/css/app.css
check 200 assets/opds/catalog.svg
check 200 assets/vendor/pdfjs/standard_fonts/LiberationSans-Regular.ttf
check 200 assets/vendor/pdfjs/cmaps/Adobe-CNS1-UCS2.bcmap
curl -fsSI "$base/assets/vendor/pdfjs/pdf.worker.min.mjs" | grep -qi '^Content-Type: application/javascript'
curl -fsSI "$base/assets/vendor/pdfjs/wasm/openjpeg.wasm" | grep -qi '^Content-Type: application/wasm'
mode 711 data
mode 700 data/opds-cache
mode 600 data/opds-cache/example.xml
mode 600 data/auth.key.legacy
php -r '
$zip = new ZipArchive();
$zip->open("/books/test.cbz", ZipArchive::CREATE);
$zip->addFromString("1.png", base64_decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+aJ1sAAAAASUVORK5CYII="));
$zip->close();'
runtime php -r 'require "bootstrap.php"; (new Calibre\Services\ScanScheduleService(__DIR__))->enqueueManual("rebuild", 0);'
runtime books-worker --app-root /var/www/html --once
runtime php migrate.php status >/dev/null
id=$(runtime php -r 'echo (new PDO("sqlite:data/library_index.sqlite"))->query("SELECT id FROM books LIMIT 1")->fetchColumn();')
test -n "$id"
auth="$AUTH_USERNAME:$AUTH_PASSWORD"
check 200 opds -u "$auth"
token=$(runtime php -r 'require "bootstrap.php"; echo (new Calibre\Services\AuthService(__DIR__))->rotateApiToken(1);')
test -n "$token"
check 200 "opds/$token"
check 200 "opds.php?feed=cover&id=$id" -u "$auth"
set -- data/thumb/*.png
mode 644 "$1"
cmp "$1" /tmp/response
check 200 "opds.php?feed=download&id=$id&format=cbz" -u "$auth"
cmp /books/test.cbz /tmp/response
for file in data/*.sqlite data/auth.key data/*.log data/opds-cache/*.xml data/opds-identity.json; do
  mode 600 "$file"
done
echo "PASS nginx, PHP, SQLite, worker scan, OPDS, covers, X-Accel and permissions"
TEST

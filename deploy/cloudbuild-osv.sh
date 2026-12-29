#!/usr/bin/env bash
# Pipeline dependency scan (cloudbuild.yaml, DECISIONS D22). Runs OSV-Scanner on the dev lockfile.
# The release is pinned and its sha256 is checked before it runs, the same pin as scripts/check.sh.
# The app itself has no runtime dependencies, so this covers the test tooling the build installs.
# Usage: bash deploy/cloudbuild-osv.sh   (run from the repo root)
set -euo pipefail
VERSION="2.7.1"
SHA256="fb7dab19a8bd9bbe5c3189f09d4b7ee1820c9553a23bac202648a56efd2f6ee8"
BIN="osv-scanner_linux_amd64"
TMP="$(mktemp -d)"
curl -sSfL -o "$TMP/$BIN" "https://github.com/google/osv-scanner/releases/download/v${VERSION}/${BIN}"
echo "${SHA256}  $TMP/${BIN}" | sha256sum -c -
chmod 0755 "$TMP/$BIN"
exec "$TMP/$BIN" scan source -L requirements-dev.txt

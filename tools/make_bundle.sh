#!/usr/bin/env bash
# Make an installable bundle from this repository.
#   bash tools/make_bundle.sh <standalone CPython 3.14 folder> <wheelhouse folder> <out folder>
#
# The bundle is this repository plus two things it does not hold: a standalone CPython 3.14 for the target machine
# (python-build-standalone; `uv python install 3.14` puts one under ~/.local/share/uv/python/) and the wheels named in
# requirements.lock (pip download --only-binary=:all: --require-hashes -r requirements.lock, plus the English
# language model wheel en_core_web_sm 3.8.0 from the spaCy project's releases). setup.sh checks every file against
# MANIFEST.sha256 and every wheel against its hash before it installs anything.
set -euo pipefail
PYHOME=$(cd "$1" && pwd); WHEELS=$(cd "$2" && pwd); OUT=$3
REPO=$(cd "$(dirname "$0")/.." && pwd); VERSION=$(cat "$REPO/VERSION"); NAME="dungeonos-preview-$VERSION"
rm -rf "$OUT/$NAME"; mkdir -p "$OUT/$NAME/wheels" "$OUT/$NAME/python"
( cd "$REPO" && tar -cf - --exclude=.git --exclude=.github --exclude=tools --exclude=docs --exclude=requirements.lock \
    --exclude=SOURCE-MANIFEST.sha256 --exclude=CONTRIBUTING.md --exclude=CREDITS.md --exclude=README.md --exclude=LICENSE . ) | tar -xf - -C "$OUT/$NAME"
cp "$REPO/docs/INSTALL.md" "$OUT/$NAME/README.md"
cp "$WHEELS"/*.whl "$OUT/$NAME/wheels/"; cp "$REPO/requirements.lock" "$OUT/$NAME/wheels/requirements.lock"
PYV=$("$PYHOME/bin/python3" -c 'import platform; print(platform.python_version())')
tar -czf "$OUT/$NAME/python/cpython-$PYV-linux-$(uname -m).tar.gz" --exclude=__pycache__ -C "$(dirname "$PYHOME")" --transform "s,^$(basename "$PYHOME"),python," "$(basename "$PYHOME")"
( cd "$OUT/$NAME" && find . -type f ! -name MANIFEST.sha256 | sed 's,^\./,,' | LC_ALL=C sort | xargs sha256sum > MANIFEST.sha256 )
chmod +x "$OUT/$NAME/setup.sh" "$OUT/$NAME"/bin/*
tar -czf "$OUT/$NAME.tar.gz" -C "$OUT" "$NAME"; ( cd "$OUT" && sha256sum "$NAME.tar.gz" > "$NAME.tar.gz.sha256" )
echo "bundle: $OUT/$NAME.tar.gz"; python3 "$REPO/tools/verify_install.py"

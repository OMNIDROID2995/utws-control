#!/bin/sh
# Bildschirmfotos eines Demo-Durchlaufs.  Aufruf: tools/snapshot.sh <zielordner> [szenario]
here=$(dirname "$(readlink -f "$0")")
exec "$here/headless.sh" "$here/snapshot.py" "$@"

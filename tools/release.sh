#!/bin/bash
# Baut die beiden Release-Pakete aus dem letzten Commit in den Projektstamm:
#   UTWS-Control-<version>.apk              (signiert, wenn keystore.properties vorhanden ist)
#   utws-control-<version>-<rel>-any.pkg.tar.zst
# Gebaut wird in einem neutralen Ordner unter /tmp. Die Pakete enthalten dadurch weder den eigenen
# Projektpfad noch (in .BUILDINFO) die Liste der auf diesem Rechner installierten Pakete.
set -euo pipefail
root=$(dirname "$(dirname "$(readlink -f "$0")")")
cd "$root"
[[ -z $(git status --porcelain) ]] || { echo "Es gibt Änderungen ohne Commit – bitte zuerst committen." >&2; exit 1; }
work=$(mktemp -d /tmp/utws-control-release.XXXXXX)
trap 'rm -rf -- "${work:?}"' EXIT
git archive HEAD | tar -x -C "$work"

[[ -f local.properties ]] && cp local.properties "$work/"
if [[ -f keystore.properties ]]; then
  sed "s#^storeFile=\\([^/]\\)#storeFile=$root/\\1#" keystore.properties > "$work/keystore.properties"
  chmod 600 "$work/keystore.properties"
fi
cd "$work"
version=$(sed -n 's/^ *versionName = "\(.*\)"/\1/p' app/build.gradle.kts)
./gradlew -q testDebugUnitTest assembleRelease
cp app/build/outputs/apk/release/app-release*.apk "$root/UTWS-Control-$version.apk"

# PACMAN=true: keine Paketliste dieses Rechners in .BUILDINFO; deshalb auch ohne Abhängigkeitsprüfung (-d).
PACMAN=true PKGDEST="$root" desktop/build-package.sh -d

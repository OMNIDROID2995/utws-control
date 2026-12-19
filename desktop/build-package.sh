#!/bin/sh
# Baut das Pacman-Paket und sagt, wie es installiert wird. PKGDEST=<ordner> legt es woanders ab.
set -e
cd "$(dirname "$(readlink -f "$0")")/packaging"
makepkg -f "$@"
package=$(makepkg --packagelist | grep -v -e '-debug-' | head -n 1)
echo
echo "Paket gebaut: $package"
echo "Installieren:  sudo pacman -U \"$package\""
echo "Entfernen:     sudo pacman -R utws-control"

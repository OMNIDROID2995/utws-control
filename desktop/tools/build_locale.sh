#!/bin/sh
# Übersetzt po/<sprache>.po nach src/utws5/data/locale/<sprache>/LC_MESSAGES/utws-control.mo.
# Die App liest ihre Kataloge aus dem eigenen Paketordner – so funktionieren sie auch aus dem Quellbaum.
# Aufruf: tools/build_locale.sh
set -e
cd "$(dirname "$(readlink -f "$0")")/.."
for language in $(cat po/LINGUAS); do
  target="src/utws5/data/locale/$language/LC_MESSAGES"
  # Nur vollständig übersetzte Sprachen werden ausgeliefert; die App bietet genau die an, deren Katalog es gibt.
  if [ -f "po/$language.po" ] && python3 tools/check_po.py "$language" >/dev/null; then
    mkdir -p "$target"
    # Ohne --check-format: Die App ersetzt %d selbst, deshalb darf die Zahl in Formen wie "zwei Minuten" (Arabisch)
    # fehlen. Die Platzhalter hat check_po.py oben schon geprüft.
    msgfmt --check-header --check-domain --output-file="$target/utws-control.mo" "po/$language.po"
    echo "$language: Katalog gebaut"
  else
    if [ -f "$target/utws-control.mo" ]; then
      echo "$language: unvollständig – der vorhandene Katalog $target/utws-control.mo ist veraltet, bitte von Hand entfernen" >&2
      exit 1
    fi
    echo "$language: noch nicht vollständig übersetzt, ausgelassen"
  fi
done

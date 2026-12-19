#!/bin/sh
# Liest alle übersetzbaren Texte aus dem Quelltext neu aus (po/utws-control.pot) und gleicht die
# Sprachdateien po/<sprache>.po damit ab. Ausgangssprache ist Deutsch; msgid = deutscher Text.
# Aufruf: tools/update_po.sh
set -e
cd "$(dirname "$(readlink -f "$0")")/.."
find src/utws5 -name '*.py' | LC_ALL=C sort > po/POTFILES
xgettext --language=Python --from-code=UTF-8 --keyword=_ --keyword=N_ --keyword=ngettext:1,2 \
  --add-comments=TRANSLATORS --sort-by-file --no-wrap \
  --package-name=utws-control --package-version="$(sed -n 's/^VERSION = "\(.*\)"/\1/p' src/utws5/__init__.py)" \
  --copyright-holder="" --msgid-bugs-address="utws-control" \
  --files-from=po/POTFILES --output=po/utws-control.pot
sed -i -e 's/charset=CHARSET/charset=UTF-8/' -e '/^"POT-Creation-Date:/d' po/utws-control.pot
for language in $(cat po/LINGUAS); do
  if [ -f "po/$language.po" ]; then
    msgmerge --quiet --update --backup=none --no-wrap --no-fuzzy-matching "po/$language.po" po/utws-control.pot
  fi
done
echo "Texte: $(grep -c '^msgid ' po/utws-control.pot)"

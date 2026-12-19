#!/bin/sh
# Führt ein Python-Skript in einem unsichtbaren Compositor mit eigenem D-Bus aus, damit beim
# Testen nichts auf dem echten Bildschirm erscheint.
# Aufruf: tools/headless.sh <skript.py> [argumente …]
exec dbus-run-session -- sh -c '
  name="fiio-headless-$$"
  mutter --headless --no-x11 --wayland-display "$name" --virtual-monitor 1600x1000 >/dev/null 2>&1 &
  compositor=$!
  i=0; while [ $i -lt 80 ] && [ ! -S "$XDG_RUNTIME_DIR/$name" ]; do sleep 0.5; i=$((i + 1)); done
  WAYLAND_DISPLAY="$name" GDK_BACKEND=wayland python3 "$@"
  status=$?
  kill $compositor; wait $compositor 2>/dev/null
  exit $status
' sh "$@"

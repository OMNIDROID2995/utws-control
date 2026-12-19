# UTWS Control – Desktop (GNOME)

Die Desktop-Ausgabe der Steuer-App für den FiiO UTWS5 (2025): Python, GTK 4 und libadwaita,
gebaut für das aktuelle GNOME unter Arch Linux. Funktionsumfang und Profilformat entsprechen der
Android-App; exportierte Profile (`.json`) lassen sich in beide Richtungen austauschen.

## Installieren

```bash
./build-package.sh        # baut packaging/utws-control-<version>-1-any.pkg.tar.zst und nennt den Befehl
sudo pacman -U packaging/utws-control-*.pkg.tar.zst
sudo pacman -R utws-control                    # wieder entfernen
```

Danach steht „UTWS Control“ in der Anwendungsübersicht; im Terminal heißt der Befehl `utws-control`.
Einstellungen und Profile liegen in `~/.config/utws-control/` und bleiben beim Entfernen des Pakets
erhalten.

Ohne Installation, direkt aus dem Quellbaum: `python3 run.py`.

## Erste Schritte

1. Bluetooth einschalten und den UTWS5 in den GNOME-Einstellungen koppeln und verbinden.
2. App starten, „Gerät wählen“. Hängt der UTWS5 schon am Rechner, baut die App den Steuerkanal von
   selbst auf – auch später jedes Mal, wenn er sich verbindet. „Verbinden“ holt ihn aktiv heran.
3. Der Steuerkanal verträgt nur eine App: Wer sich zuerst verbindet, behält die Kontrolle. Eine Steuer-App
   auf dem Telefon vorher trennen; ein zweiter Verbindungsversuch kann die bestehende Verbindung stören.

## Bedienung

- **Seitenleiste** mit Übersicht, Ambient, Equalizer, Audio, Gerät (`Strg+1` … `Strg+5`). In schmalen
  Fenstern klappt sie ein; der Equalizer blendet dann auch seine Listen aus.
- **Equalizer**: links „Im Verstärker“ (die sieben festen Presets und die beiden Slots UserEq1/UserEq2) und
  „Bibliothek“ (Profile, die in der App liegen). Ein Klick auf ein Preset aktiviert es im Verstärker. Slots
  und Profile lassen sich bearbeiten: Punkte in der Kurve ziehen (Umschalt: nur Gain, Mausrad: Güte,
  Pfeiltasten), senkrechte Regler je Band, darunter die genauen Werte. „In den Verstärker laden“ schreibt
  ein Profil samt Namen in einen Slot; danach gehören beide zusammen und Änderungen wirken auf beide.
  Import aus der AutoEq-Datenbank (`Strg+F`), aus Dateien (`Strg+O`, oder Datei aufs Fenster ziehen)
  und aus der Zwischenablage (`Strg+Umschalt+V`). Alle Kürzel: `Strg+?`.
- **Lange Namen**: Ein Slotname fasst von Haus aus acht Zeichen. „Lange Namen einrichten“ nutzt den
  dritten Slot (UserEq3) als Namensspeicher (NameExt2); er wird nie als Preset angeboten oder aktiviert.
- **EQ-Sperre**: Ist der Equalizer am Gerät aus, wird nichts EQ-bezogenes gesendet – kein
  Presetwechsel, keine Werte, kein Laden in einen Slot, kein Umbenennen. Profile anlegen, importieren
  und (solange sie in keinem Slot stecken) bearbeiten geht weiter.
- **Abgleich**: Die Bibliothek lässt sich mit anderen UTWS-Control-Apps im lokalen Netz abgleichen
  (Knopf mit den zwei Pfeilen über der Bibliothek). Geräte mit demselben Sync-Code finden sich über
  Avahi von selbst und gleichen ab, sobald sie sich sehen oder sich etwas ändert.
- **Audio**: Lautstärken und Balance, DAC-Tiefpassfilter mit Impulsantwort und Hinweisen, Codecs des
  Verstärkers (Änderung startet den Verstärker neu), Sprache der Ansagen. Darunter das Bluetooth-Audio dieses
  Rechners (Codec, LDAC-Qualität, SBC-XQ) und der SBC-XQ-Fix: unter PipeWire baut ein Skript im
  Terminal das Paket `pipewire-audio` mit Bitpool 53 neu und installiert es, unter PulseAudio genügt
  ein Eintrag im Startskript und ein Neustart des Dienstes. Die Seite zeigt, ob der Fix aktiv ist.
- **Gerät**: Status-LEDs, automatisches Ausschalten, die Bedienung der Tasten in der aktuellen
  Belegung, Verstärker ausschalten, Kopplung zurücksetzen (beides mit Rückfrage), Verbindung, Sprache der
  App (neun Sprachen, sonst die des Systems), Hintergrundbetrieb und Diagnose.
- **Im Hintergrund**: Das Fenster zu schließen beendet die App nicht (abschaltbar auf der Seite „Gerät“,
  beendet wird über „Beenden“ oder Strg+Q). Sie sitzt dann als Symbol im Benachrichtigungsbereich
  (StatusNotifierItem; unter GNOME mit der Erweiterung „AppIndicator and KStatusNotifierItem
  Support“) – mit Akkustand, aktivem Codec, Schaltern für Ambient und Equalizer und Presetwechsel.
  „Beim Anmelden starten“ legt `~/.config/autostart/io.github.omnidroid2995.TwsControl.desktop` an und startet die
  App mit `--background` ohne Fenster.

## Aufbau

| Modul (`src/utws5/`) | Inhalt |
|---|---|
| `gaia.py` | Frame-Format, Befehls-Whitelist mit Prüfung je Befehl, Request/Response-Client, RFCOMM-Transport (BlueZ-Socket, Kanal 1) |
| `names.py` | lange Slot-Namen (NameExt2): Wörterbuch-Kompression, Ablage in UserEq3 |
| `peq.py`, `eqio.py`, `autoeq.py` | Profilmodell, Filterkurven, Band-Codec; Import/Export; AutoEq-Datenbank |
| `controller.py` | die eine Stelle, die mit dem Gerät spricht: Sitzung, Auslesen, gebündeltes Schreiben, Nachlesen, EQ-Sperre |
| `sync.py`, `avahi.py` | Abgleich der Bibliothek im lokalen Netz; Geräteerkennung über Avahi (DNS-SD) |
| `sysaudio.py`, `data/sbc-xq-fix.sh` | Audiosystem des Rechners erkennen, Codec-Einstellungen, SBC-XQ-Fix |
| `fake.py` | simuliertes Gerät für Tests und Prüfläufe |
| `model.py`, `store.py`, `i18n.py` | Anwendungslogik ohne GTK; Einstellungen und Bibliothek als JSON; Sprache |
| `bluez.py`, `tray.py`, `autostart.py`, `keepalive.py` | gekoppelte Geräte, Tray-Symbol, Start beim Anmelden, Dauer-Stream für „Sprachoptimiertes Profil halten“ |
| `ui/` | Fenster, die fünf Seiten, EQ-Kurve, Impulsantworten, Dialoge |

Die Sicherheitsregeln aus dem Reverse Engineering gelten unverändert und stecken in `gaia.py`:
nur Befehle von der Whitelist, jede Payload wird geprüft; das Button-Schema (`cc15`) wird nur gelesen;
UserEq3 (`cc1a 09`) wird nie aktiviert; Ausschalten (`cc09 03`) und Kopplungs-Reset (`cc07`) gehen nur
über einen eigenen Weg mit fester Payload und in der Oberfläche nur nach Rückfrage; nach dem
Verbinden prüft `cc05`, ob der Verstärker antwortet – sonst wird nichts weiter gesendet.
`tests/test_gaia.py` prüft das.

## Sprachen

Deutsch ist die Ausgangssprache (die deutschen Texte stehen im Quelltext). Übersetzungen liegen als
`po/<sprache>.po` vor: en, zh, hi, es, fr, ar, bn, pt.

```bash
tools/update_po.sh        # Texte neu aus dem Quelltext lesen, po-Dateien abgleichen
tools/check_po.py         # Vollständigkeit, Platzhalter, Pluralformen prüfen
tools/build_locale.sh     # po → src/utws5/data/locale/<sprache>/LC_MESSAGES/utws-control.mo
tools/build_metadata.py   # Starter und Metadaten unter data/ mit den Übersetzungen aus po/extra/ füllen
```

## Prüfen

```bash
python3 -m pytest tests                      # Protokoll, Namen, Abgleich, Import/Export, Controller, Logik, Paketangaben
tools/headless.sh tools/check_ui.py          # bedient die echte Oberfläche gegen das simulierte Gerät
tools/snapshot.sh <ordner> [szenario] [sprache]   # Bildschirmfotos eines Durchlaufs
```

Die beiden letzten laufen in einem unsichtbaren Compositor mit eigenem Einstellungsordner; auf dem
Bildschirm erscheint nichts und `~/.config` bleibt unberührt.

## Name, Icon, Bilder

- Name, Kennung und Version: `src/utws5/__init__.py` (dazu `meson.build`, `packaging/PKGBUILD` und
  die Dateien unter `data/`; `tests/test_packaging.py` hält sie beisammen).
- Icons und Foto: Die eigenen Zeichnungen liegen in `../artwork/` (`python3 tools/make_assets.py`).

# UTWS Control – Desktop (GNOME)

The desktop edition of the control app for the FiiO UTWS5 (2025): Python, GTK 4 and libadwaita, built for
current GNOME on Arch Linux. Features and profile format match the Android app. Exported profiles (`.json`)
work in both directions.

## Install

Download the package from the [releases page](https://github.com/OMNIDROID2995/utws-control/releases) or build
it yourself:

```bash
./build-package.sh        # builds packaging/utws-control-<version>-<release>-any.pkg.tar.zst and prints the command
sudo pacman -U packaging/utws-control-*.pkg.tar.zst
sudo pacman -R utws-control                    # uninstall
```

"UTWS Control" then appears in the app overview. The terminal command is `utws-control`. Settings and profiles
are stored in `~/.config/utws-control/` and stay there when the package is removed.

To run it from the source tree without installing: `python3 run.py`.

## Getting started

1. Turn on Bluetooth, then pair and connect the UTWS5 in the GNOME settings.
2. Start the app and choose the device. If the UTWS5 is already connected to the computer, the app opens the
   control channel on its own, and does so again every time the amplifier connects. "Connect" actively brings
   the amplifier over to this computer.
3. Only one app can use the control channel, and the one that connects first keeps control. Disconnect a
   control app on your phone first, otherwise the whole Bluetooth connection can drop for a moment.

## Using the app

- **Sidebar** with Overview, Ambient, Equalizer, Audio and Device (`Ctrl+1` … `Ctrl+5`). It collapses in narrow
  windows, and the equalizer then hides its lists as well.
- **Equalizer**: on the left are the presets in the amplifier (the seven built-in ones and the two slots UserEq1
  and UserEq2) and the library (profiles stored in the app). Clicking a preset activates it in the amplifier.
  Slots and profiles can be edited: drag the points in the curve (Shift: gain only, mouse wheel: Q, arrow keys),
  use the vertical slider of each band, or enter exact values below. Loading a profile into the amplifier writes
  it to a slot together with its name. The two are then linked, and changes apply to both. Import from the AutoEq
  database (`Ctrl+F`), from files (`Ctrl+O`, or drop a file onto the window) and from the clipboard
  (`Ctrl+Shift+V`). All shortcuts: `Ctrl+?`.
- **Long names**: by default, a slot name holds eight characters. Setting up long names uses the third slot
  (UserEq3) as a name store (NameExt2). It is never offered or activated as a preset.
- **EQ lock**: while the equalizer is turned off on the device, nothing related to the EQ is sent. No preset
  change, no values, no loading into a slot, no renaming. Profiles can still be created, imported and (as long
  as they are not in a slot) edited.
- **Sync**: the library can be synced with other UTWS Control apps on the local network (button with the two
  arrows above the library). Devices with the same sync code find each other through Avahi and sync as soon as
  they see each other or something changes.
- **Audio**: volumes and balance, DAC low-pass filter with impulse response and notes, codecs of the amplifier
  (a change restarts the amplifier), language of the voice prompts. Also the Bluetooth audio of this computer
  (codec, LDAC quality, SBC-XQ) and the SBC-XQ fix: on PipeWire, a script in the terminal rebuilds the
  `pipewire-audio` package with bitpool 53 and installs it. On PulseAudio, an entry in the startup script and a
  restart of the service are enough. The page shows whether the fix is active.
- **Device**: status LEDs, automatic power-off, what the buttons do with the current scheme, turn off the
  amplifier, reset pairing (both ask first), connection, app language (nine languages, system language by
  default), running in the background, and diagnostics.
- **In the background**: closing the window does not quit the app (can be changed on the Device page; quit with
  the menu entry or `Ctrl+Q`). It then sits in the notification area (StatusNotifierItem; on GNOME with the
  "AppIndicator and KStatusNotifierItem Support" extension) and shows battery levels and the active codec, with
  switches for ambient mode and equalizer and a preset menu. Starting at login creates
  `~/.config/autostart/io.github.omnidroid2995.TwsControl.desktop`, which starts the app with `--background`
  and without a window.

## Structure

| Module (`src/utws5/`) | Content |
|---|---|
| `gaia.py` | frame format, command whitelist with a check per command, request/response client, RFCOMM transport (BlueZ socket, channel 1) |
| `names.py` | long slot names (NameExt2): dictionary compression, storage in UserEq3 |
| `peq.py`, `eqio.py`, `autoeq.py` | profile model, filter curves, band codec; import/export; AutoEq database |
| `controller.py` | the only place that talks to the device: session, reading, bundled writing, reading back, EQ lock |
| `sync.py`, `avahi.py` | library sync on the local network; discovery through Avahi (DNS-SD) |
| `sysaudio.py`, `data/sbc-xq-fix.sh` | detects the audio system of the computer, codec settings, SBC-XQ fix |
| `fake.py` | simulated device for tests |
| `model.py`, `store.py`, `i18n.py` | application logic without GTK; settings and library as JSON; language |
| `bluez.py`, `tray.py`, `autostart.py`, `keepalive.py` | paired devices, tray icon, start at login, continuous stream that keeps the voice-optimized profile active |
| `ui/` | window, the five pages, start animation, EQ curve, impulse responses, dialogs |

The safety rules from [docs/PROTOCOL.md](../docs/PROTOCOL.md) are implemented in `gaia.py`: only whitelisted
commands are sent, and every payload is checked. The button scheme (`cc15`) is only read. UserEq3 (`cc1a 09`) is
never activated. Shutting down (`cc09 03`) and resetting the pairing (`cc07`) use a separate path with a fixed
payload, and the interface always asks first. After connecting, `cc05` checks whether the amplifier responds. If it
does not, nothing else is sent. `tests/test_gaia.py` verifies this.

The comments in the source code are in German.

## Languages

German is the source language (the German texts are in the source code). Translations are in
`po/<language>.po`: en, zh, hi, es, fr, ar, bn, pt.

```bash
tools/update_po.sh        # extract the texts from the source code again and update the po files
tools/check_po.py         # check completeness, placeholders and plural forms
tools/build_locale.sh     # po → src/utws5/data/locale/<language>/LC_MESSAGES/utws-control.mo
tools/build_metadata.py   # fill the launcher and metadata in data/ with the translations from po/extra/
```

## Testing

```bash
python3 -m pytest tests                      # protocol, names, sync, import/export, controller, logic, package metadata
tools/headless.sh tools/check_ui.py          # operates the real interface against the simulated device
tools/snapshot.sh <folder> [scenario] [language]   # screenshots of a run ("readme" creates the ones in docs/)
```

The last two run in an invisible compositor with their own settings folder. Nothing appears on the screen, and
`~/.config` is not touched.

## Name, icon, images

- Name, ID and version: `src/utws5/__init__.py` (also in `meson.build`, `packaging/PKGBUILD` and the files in
  `data/`; `tests/test_packaging.py` keeps them consistent).
- Icons and device image: the drawings are in `../artwork/` (`python3 tools/make_assets.py`).

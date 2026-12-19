# UTWS Control

Unofficial companion app for the **FiiO UTWS5 (2025)** true wireless IEM amplifier, for **Android**
and **Linux (GNOME)**.

> **Not a FiiO product.** This project is not affiliated with, endorsed by or supported by FiiO.
> FiiO and UTWS5 are names of their respective owner and only say which hardware is supported.
> Use at your own risk.

**Supported:** UTWS5 (2025) only. Other UTWS models are untested. They may use different commands, so
please do not use the app with them.

## Features

- Ambient mode with all 16 levels, restored after power-on
- 10-band parametric equalizer with profile library, AutoEq search and APO / GraphicEQ import
- Long preset names stored on the amplifier
- DAC filter, volumes, balance, voice prompt language, codec selection, device settings
- Codec settings of the phone or computer, including an optional SBC-XQ bitpool fix for PipeWire
- Library sync between devices on the local network
- English, German, Chinese, Hindi, Spanish, French, Arabic, Bengali, Portuguese

The translations have not been reviewed by native speakers. Corrections are welcome.

## Download

Ready-made packages (APK for Android, pacman package for Arch Linux) are on the
[releases page](https://github.com/OMNIDROID2995/utws-control/releases).

## Android (10 or newer)

```bash
./gradlew installDebug                     # phone connected via USB debugging
./gradlew testDebugUnitTest lintDebug      # tests and lint
```

Needs the Android SDK (path in `local.properties`). `./gradlew assembleRelease` builds an unsigned
release unless a `keystore.properties` with your own key exists.

Only one app can control the amplifier at a time, even across devices: the one that connects first
keeps control. Disconnect any other control app (including FiiO's own) first. Using a second one at
the same time can briefly drop the whole Bluetooth connection, including audio.

## Linux

Python, GTK 4 and libadwaita, packaged for Arch Linux. See [desktop/README.md](desktop/README.md) (German).

```bash
desktop/build-package.sh                   # prints the pacman -U command
```

## Protocol

The observed control protocol is documented in [docs/PROTOCOL.md](docs/PROTOCOL.md) (German).
The apps only send commands from a fixed whitelist. Guessing command ids can reset the device.

## Images

Icon and device illustration are original drawings in [artwork/](artwork/). `tools/prepare_assets.py`
and `desktop/tools/make_assets.py` turn them into the app assets.

## Credits

Headphone correction data comes from [AutoEq](https://github.com/jaakkopasanen/AutoEq), downloaded
at runtime. The dictionary for long preset names is derived from AutoEq model names.

## License

[GPL-3.0](LICENSE). It covers the code and artwork in this repository, not FiiO's hardware, firmware or names.

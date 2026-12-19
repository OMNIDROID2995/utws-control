# UTWS Control

A project that makes the **FiiO UTWS5 (2025)** a lot nicer to use. It also brings ambient mode back on
firmware v1.0 and makes it configurable. On top of that, there are a few other nice features. For **Android**
and **Linux**.

> This is not an official FiiO project and is not affiliated with FiiO in any way.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/screenshots/overview-dark.webp">
  <img src="docs/screenshots/overview.webp" alt="Overview of the desktop app and the Android app">
</picture>

> [!NOTE]
> **To everyone who wants to fork this project, and to FiiO, in case someone from the company is reading this:**
>
> Please do fork it. I'm begging you. iOS fork, Windows fork… bring it on.
>
> And FiiO… help yourselves. Get inspired. Maybe I'll even get myself the newer FiiO UTWS17 (TWS LINK) one
> day. If this project really got things moving in your software and firmware policy, FiiO would be leading
> the pack in this niche. Listening to the community can take a company to the top pretty quickly. And
> actually, I love FiiO.

## Why this exists

I'm tired of seeing really good hardware hit the market and then hardly ever reach its full potential. With
FiiO, you unfortunately often have to put up with badly made software. I don't want to put the blame directly
on FiiO or bash them for it. After all, there is Qualcomm hardware in almost every FiiO product with
Bluetooth. And Qualcomm is, at least to me, what Nvidia was to the Linux community years ago. "So Qualcomm…

f… y…"

## What it does differently

- **No waiting.** This app does not show you loading spinners for seconds on end. Most settings of the
  UTWS5 (2025) can be changed right away.
- **Codec settings on Android.** As a bonus, the Android app controls the codec settings from the developer
  options directly, for example the LDAC quality: automatic, 330 kbps, 660 kbps, 990 kbps and more.
- **Codec settings on Linux.** No problem at all in the Arch Linux app, because Linux.
- **Not just for GNOME.** The desktop app is built for GNOME, but should run on any other desktop environment
  with the required GTK packages. I may work on a Flatpak package in the future.
- **Long preset names.** Far more than 8 characters when naming a preset. WAY more. The price: you have to give
  up one of the three user EQ presets with this app, because the UserEq3 slot stores the names for UserEq1
  and UserEq2.
- **EQ presets in sync.** In return, your EQ presets can be synced between all devices on your local network
  that have the companion app installed.

## Before you install

> [!IMPORTANT]
> **Do this before you install this app and uninstall the official FiiO Control app:**
>
> Set the **Button Control Scheme** to **profile 3** in FiiO Control. It is the only profile that still lets you
> toggle ambient mode on firmware v1.0, with a triple press on the left earhook.
>
> My app keeps profile 3 and cannot switch to another one, so that ambient mode stays as usable as possible.
> The sound profile and the ambient level can be adjusted in the app.

> [!WARNING]
> **Only the UTWS5 (2025) is supported.** Other UTWS models are untested and may use different commands, so
> please do not use the app with them.

## Help add other devices

I'm willing to add support for other devices if you send me Bluetooth recordings (HCI snoop logs) of FiiO's own
app together with a table that documents what you did. Without the table I can't tell which command belongs
to which action.

1. On an Android phone, turn on **Enable Bluetooth HCI snoop log** in the developer options, then turn Bluetooth
   off and on again.
2. Open FiiO's own app and change **one setting at a time**, a few seconds apart. Write down each step.
3. Create a bug report in the developer options (or run `adb bugreport`). On most phones the log is in the ZIP
   file as `btsnoop_hci.log`.

| Time | Action in FiiO's app | Old value | New value |
|---|---|---|---|
| 14:03:10 | Connected to the device | – | – |
| 14:03:25 | EQ preset | Jazz | Pop |
| 14:03:40 | Media volume | 15 | 16 |

Please also state the exact device model, its firmware version and the version of FiiO's app.

> [!CAUTION]
> **Do not post these logs publicly.** They can contain Bluetooth addresses and keys, device names, contacts and
> other private data, and the bug report contains even more. Record with only the one device connected, send just
> `btsnoop_hci.log` and never the whole bug report. Open an [issue](https://github.com/OMNIDROID2995/utws-control/issues)
> with the model and your table first, then we'll find a private way to send the log.

## Open source

This is an open source project. You can read and check all of the code. Everything here is out in the open,
but please note that **you use this software at your own risk**. Pull requests, reports of any kind,
suggestions and so on are very welcome.

## More screenshots

### Android

<p align="center">
  <img src="docs/screenshots/android-overview.webp" width="32%" alt="Overview with battery levels, ambient mode and equalizer">
  <img src="docs/screenshots/android-equalizer.webp" width="32%" alt="Parametric equalizer with ten bands">
  <img src="docs/screenshots/android-autoeq.webp" width="32%" alt="Searching the AutoEq database">
</p>
<p align="center">
  <img src="docs/screenshots/android-ambient.webp" width="32%" alt="Ambient mode with 16 levels">
  <img src="docs/screenshots/android-dac-filter.webp" width="32%" alt="DAC filters with impulse responses">
  <img src="docs/screenshots/android-equalizer-dark.webp" width="32%" alt="Equalizer in dark mode">
</p>

### Linux (GNOME)

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/screenshots/desktop-equalizer-dark.webp">
  <img src="docs/screenshots/desktop-equalizer.webp" alt="Equalizer with the presets in the amplifier and the profile library">
</picture>

<details>
<summary>More desktop screenshots</summary>

![DAC filters with impulse responses](docs/screenshots/desktop-dac-filter.webp)

![Device settings and button controls](docs/screenshots/desktop-device.webp)

</details>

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

Ready-made packages are on the [releases page](https://github.com/OMNIDROID2995/utws-control/releases/latest). Please read
[Before you install](#before-you-install) first.

**Android (10 or newer)**

1. Download the `UTWS-Control-….apk` file on your phone and open it. Android asks once to allow installs from that source.
2. Pair the UTWS5 in the Bluetooth settings.
3. Open UTWS Control, grant the "Nearby devices" permission and choose the amplifier.

**Arch Linux**

1. Download the `utws-control-….pkg.tar.zst` file.
2. Install it: `sudo pacman -U utws-control-*.pkg.tar.zst`
3. Pair the UTWS5 in the Bluetooth settings, then start UTWS Control from the app overview.

**Other Linux distributions:** there is no ready-made package yet. See [desktop/README.md](desktop/README.md) for running
it from the source code.

> [!TIP]
> **For the best experience on Android**, allow the app to run in the background without restrictions: open the
> app's page in the Android settings, go to the battery settings, allow background usage and choose
> **Unrestricted**. The exact names differ between manufacturers. Otherwise Android may stop the app and with it
> the connection to the amplifier.

## One app at a time

Only one app can control the amplifier at a time, even across devices: the one that connects first
keeps control. Disconnect any other control app (including FiiO's own) first. Using a second one at
the same time can briefly drop the whole Bluetooth connection, including audio.

## Building the Android app

```bash
./gradlew installDebug                     # phone connected via USB debugging
./gradlew testDebugUnitTest lintDebug      # tests and lint
```

Needs the Android SDK (path in `local.properties`). `./gradlew assembleRelease` builds an unsigned
release unless a `keystore.properties` with your own key exists.

## Building the Linux app

Python, GTK 4 and libadwaita, packaged for Arch Linux. See [desktop/README.md](desktop/README.md).

```bash
desktop/build-package.sh                   # prints the pacman -U command
```

## Protocol

The observed control protocol is documented in [docs/PROTOCOL.md](docs/PROTOCOL.md).
The apps only send commands from a fixed whitelist. Guessing command ids can reset the device.

## Images

Icon and device illustration are original drawings in [artwork/](artwork/). `tools/prepare_assets.py`
and `desktop/tools/make_assets.py` turn them into the app assets.

## Credits

Headphone correction data comes from [AutoEq](https://github.com/jaakkopasanen/AutoEq), downloaded
at runtime. The dictionary for long preset names is derived from AutoEq model names.
AutoEq is MIT licensed, Copyright (c) 2018-2022 Jaakko Pasanen. The full license texts of everything included in the
packages are in [third_party_notices.txt](app/src/main/assets/third_party_notices.txt).

## License

[MIT](LICENSE). Use it for whatever you like, also in closed-source apps. And yes, FiiO, that includes you. Just keep
the copyright notice. The license covers the code and artwork in this repository, not FiiO's hardware, firmware or
names.

FiiO and UTWS5 are names of their respective owner and are used here only to say which hardware is supported.

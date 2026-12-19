#!/usr/bin/env bash
# UTWS Control – SBC-XQ-Fix für PipeWire (Arch Linux)
#
# Baut das installierte PipeWire aus den offiziellen Arch-Paketquellen mit einer einzigen Änderung
# neu und ersetzt das Paket, dem der SBC-Codec gehört (pipewire-audio):
#
#   spa/plugins/bluez5/a2dp-codec-sbc.c, default_bitpool():
#     SBC-XQ (Dual Channel)  44,1 kHz: Bitpool 43 -> 53      48 kHz: Bitpool 39 -> 53
#
# Der Verstärker begrenzt weiterhin selbst: Es gilt das Minimum aus 53 und seinem gemeldeten Höchstwert.
# Zusätzlich kommt die Kennung UTWS_CONTROL_SBC_XQ_BITPOOL_53 in die Bibliothek; daran erkennt die
# App, ob der Fix aktiv ist. Ein PipeWire-Update überschreibt ihn, dann läuft das Skript erneut.
#
# Aufrufe:
#   sbc-xq-fix.sh                      alles, mit Rückfrage (so startet es die App im Terminal)
#   sbc-xq-fix.sh --patch-only DATEI   nur die Änderung auf eine Quelldatei anwenden (für Tests)
#   sbc-xq-fix.sh --stop-after-patch   holen, entpacken, ändern – ohne Abhängigkeiten, Build, sudo
#   sbc-xq-fix.sh --check-audio        nur prüfen, ob die Ausgabe Ton annimmt (spielt 2 s Stille)
#   Schalter: --yes (keine Rückfrage vor dem Start), --no-wait (am Ende nicht auf Enter warten),
#             --lang CODE (de = deutsch, sonst englisch; ohne Angabe gilt die Systemsprache)
#   Umgebung: UTWS_CONTROL_FIX_BASE (anderer Arbeitsordner)
set -euo pipefail

MARKER="UTWS_CONTROL_SBC_XQ_BITPOOL_53"
PLUGIN="/usr/lib/spa-0.2/bluez5/libspa-codec-bluez5-sbc.so"
REPO="https://gitlab.archlinux.org/archlinux/packaging/packages/pipewire.git"
SOURCE_FILE="spa/plugins/bluez5/a2dp-codec-sbc.c"

OLD_441='return xq ? 43 : 32;'
NEW_441='return xq ? 53 : 32;'
OLD_48='return xq ? 39 : 29;'
NEW_48='return xq ? 53 : 29;'
INCLUDE_LINE='#include <sbc/sbc.h>'

installed=0
packages_before=""
mode="full"
patch_file=""
assume_yes=0
wait_at_end=1
forced_language=""
while (($# > 0)); do
    case "$1" in
        --patch-only) mode="patch"; patch_file="${2:-}"; shift ;;
        --stop-after-patch) mode="prepare" ;;
        --check-audio) mode="check" ;;
        --yes) assume_yes=1 ;;
        --no-wait) wait_at_end=0 ;;
        --lang) forced_language="${2:-}"; shift ;;
        *) echo "Unbekannte Option / unknown option: $1" >&2; exit 64 ;;
    esac
    shift
done
[[ -t 0 ]] || wait_at_end=0

language="${forced_language:-${UTWS_CONTROL_LANG:-${LANGUAGE:-${LC_ALL:-${LC_MESSAGES:-${LANG:-en}}}}}}"
german=0
[[ "$language" == de* ]] && german=1

# say "deutsch" "english"
say() { if ((german)); then printf '%s\n' "$1"; else printf '%s\n' "$2"; fi; }
step() { printf '\n\033[1m==> '; if ((german)); then printf '%s' "$1"; else printf '%s' "$2"; fi; printf '\033[0m\n'; }

finish() {
    local code="$1"
    if ((wait_at_end)); then
        printf '\n'
        if ((german)); then read -r -p "Eingabetaste zum Schließen … " _ || true
        else read -r -p "Press Enter to close … " _ || true; fi
    fi
    exit "$code"
}

# Neu hinzugekommene bzw. verschwundene Pakete seit dem Start des Builds.
new_packages() { comm -13 <(printf '%s\n' "$packages_before") <(LC_ALL=C pacman -Qq | LC_ALL=C sort); }
lost_packages() { comm -23 <(printf '%s\n' "$packages_before") <(LC_ALL=C pacman -Qq | LC_ALL=C sort); }

# Sagt nach einem Abbruch wahrheitsgemäß, was am System anders ist, und wie man es zurücknimmt.
report_changes() {
    if ((installed)); then
        say "Das geänderte Paket ist bereits installiert." "The modified package has already been installed."
    else
        say "Das geänderte PipeWire-Paket wurde nicht installiert." "The modified PipeWire package was not installed."
    fi
    [[ -n "$packages_before" ]] || return 0
    local added lost
    added="$(new_packages | tr '\n' ' ')"
    lost="$(lost_packages | tr '\n' ' ')"
    if [[ -n "$lost" ]]; then
        say "ACHTUNG, beim Bauen entfernt: $lost" "WARNING, removed during the build: $lost"
        echo "    sudo pacman -S $lost"
    fi
    if [[ -n "$added" ]]; then
        say "Build-Abhängigkeiten sind noch installiert. Entfernen mit:" "Build dependencies are still installed. Remove them with:"
        echo "    sudo pacman -Rnu $added"
    fi
}

die() {
    printf '\n\033[1;31m'
    say "Abgebrochen: $1" "Aborted: $2"
    printf '\033[0m'
    report_changes
    finish 1
}
on_error() {
    printf '\n\033[1;31m'
    say "Fehler in Zeile $1 – der Vorgang wurde abgebrochen." "Error in line $1 – the run was aborted."
    printf '\033[0m'
    report_changes
    finish 1
}
trap 'on_error $LINENO' ERR

count_fixed() { grep -cF -- "$1" "$2" || true; }
count_line() { grep -cxF -- "$1" "$2" || true; }

# Wendet die Änderung auf die Quelldatei an. Rückgabe 0 = geändert, 1 = Stelle nicht wie erwartet.
patch_source() {
    local file="$1"
    [[ -f "$file" ]] || { say "Quelldatei fehlt: $file" "Source file missing: $file"; return 1; }
    if (($(count_fixed "$MARKER" "$file") > 0)); then
        say "Die Quelldatei enthält die Änderung schon." "The source file already contains the change."
        return 0
    fi
    if (($(count_fixed "$OLD_441" "$file") != 1 || $(count_fixed "$OLD_48" "$file") != 1 || $(count_line "$INCLUDE_LINE" "$file") != 1)); then
        say "Die erwartete Stelle in $(basename "$file") sieht in dieser PipeWire-Version anders aus." \
            "The expected code in $(basename "$file") looks different in this PipeWire version."
        say "Erwartet je genau einmal: '$OLD_441', '$OLD_48' und '$INCLUDE_LINE'." \
            "Expected exactly once each: '$OLD_441', '$OLD_48' and '$INCLUDE_LINE'."
        return 1
    fi
    sed -i \
        -e "s/${OLD_441}/${NEW_441}/" \
        -e "s/${OLD_48}/${NEW_48}/" \
        -e "/^#include <sbc\/sbc.h>\$/a\\
\\
/* UTWS Control: SBC-XQ (dual channel) uses bitpool 53 instead of 43/39. */\\
__attribute__((used)) static const char fiio_control_sbc_xq_fix[] = \"${MARKER}\";" \
        "$file"
    if (($(count_fixed "$NEW_441" "$file") != 1 || $(count_fixed "$NEW_48" "$file") != 1 || $(count_fixed "$MARKER" "$file") != 1 \
         || $(count_fixed "$OLD_441" "$file") != 0 || $(count_fixed "$OLD_48" "$file") != 0)); then
        say "Die Änderung ließ sich nicht sauber anwenden." "The change could not be applied cleanly."
        return 1
    fi
    return 0
}

if [[ "$mode" == "patch" ]]; then
    wait_at_end=0
    [[ -n "$patch_file" ]] || { echo "--patch-only braucht eine Datei / needs a file" >&2; exit 64; }
    if patch_source "$patch_file"; then exit 0; else exit 1; fi
fi

# ------------------------------------------------------------------------------- Tonprüfung

# Wartet nach dem Neustart auf eine echte Ausgabe; war Bluetooth verbunden, auf die Bluetooth-Ausgabe.
# Setzt sink (leer = keine gefunden).
sink=""
find_sink() {
    local want_bluetooth="$1" tries="$2" sinks
    while ((tries-- > 0)); do
        sinks="$(LC_ALL=C timeout 5 pactl list short sinks 2>/dev/null | awk '{print $2}' || true)"
        sink="$(grep -m1 '^bluez_output\.' <<<"$sinks" || true)"
        [[ -n "$sink" ]] && return 0
        if ((!want_bluetooth)); then
            sink="$(LC_ALL=C timeout 5 pactl get-default-sink 2>/dev/null || true)"
            [[ -n "$sink" && "$sink" != auto_null && "$sink" != @* ]] && return 0
        fi
        sleep 1
    done
    sink=""
    return 1
}

# Spielt 2 s Stille. Läuft der Ausgang, ist sie nach gut 2 s abgespielt; steht er, kommt das Programm nie zurück.
audio_flows() {
    head -c 384000 /dev/zero | timeout -k 1 12 pw-cat --playback --raw --format s16 --rate 48000 --channels 2 --target "$1" - >/dev/null 2>&1
}

check_audio() {
    local want_bluetooth="$1"
    if ! command -v pactl >/dev/null 2>&1 || ! command -v pw-cat >/dev/null 2>&1; then
        say "Tonprüfung nicht möglich (pactl oder pw-cat fehlt)." "Cannot check audio (pactl or pw-cat is missing)."
        return 0
    fi
    if ! find_sink "$want_bluetooth" 25 && ! find_sink 0 1; then
        say "Es ist keine Audioausgabe vorhanden." "There is no audio output."
        return 1
    fi
    if ((want_bluetooth)) && [[ "$sink" != bluez_output.* ]]; then
        say "Die Bluetooth-Ausgabe ist nicht zurückgekommen." "The Bluetooth output did not come back."
        return 1
    fi
    if audio_flows "$sink"; then
        say "In Ordnung: Die Ausgabe nimmt Ton an ($sink)." "OK: the output accepts audio ($sink)."
        return 0
    fi
    say "Die Ausgabe nimmt keinen Ton an ($sink)." "The output does not accept audio ($sink)."
    return 1
}

restart_audio() { systemctl --user restart pipewire pipewire-pulse wireplumber; }

# Zurück zum Originalpaket gleicher Version: aus dem pacman-Zwischenspeicher, sonst aus den Paketquellen.
restore_original() {
    local cached
    for cached in "/var/cache/pacman/pkg/$package-$version-"*.pkg.tar.zst; do
        if [[ -f "$cached" ]]; then sudo pacman -U "$cached"; return; fi
    done
    sudo pacman -S "$package"
}

if [[ "$mode" == "check" ]]; then
    wait_at_end=0
    if check_audio 0; then exit 0; else exit 1; fi
fi

# ------------------------------------------------------------------------------ Vorprüfung

printf '\033[1m'
say "UTWS Control – SBC-XQ-Fix für PipeWire" "UTWS Control – SBC-XQ fix for PipeWire"
printf '\033[0m\n'
say "Dieses Skript" "This script"
say "  1. holt die Arch-Paketquelle genau der installierten PipeWire-Version," "  1. fetches the Arch package source of exactly the installed PipeWire version,"
say "  2. setzt den Bitpool von SBC-XQ (Dual Channel) von 43/39 auf 53," "  2. raises the SBC-XQ (dual channel) bitpool from 43/39 to 53,"
say "  3. baut PipeWire mit makepkg (dauert einige Minuten; fehlende Build-Abhängigkeiten" "  3. builds PipeWire with makepkg (takes a few minutes; missing build dependencies"
say "     werden dafür installiert und danach wieder entfernt – pacman fragt jeweils nach)," "     are installed for this and removed afterwards – pacman asks each time),"
say "  4. ersetzt das eine Paket, das den SBC-Codec enthält, mit »sudo pacman -U«." "  4. replaces the one package that contains the SBC codec using »sudo pacman -U«."
say "Ein späteres PipeWire-Update überschreibt den Fix; dann einfach erneut ausführen." "A later PipeWire update overwrites the fix; just run it again then."

((EUID != 0)) || die "Bitte nicht als root starten; makepkg läuft nur als normaler Benutzer." "Do not run as root; makepkg only works as a regular user."

need=(pacman makepkg git bsdtar sed grep comm)
[[ "$mode" == "full" ]] && need+=(sudo)
for tool in "${need[@]}"; do
    command -v "$tool" >/dev/null 2>&1 || die "Das Programm »$tool« fehlt (Pakete base-devel und git installieren)." "The program »$tool« is missing (install the packages base-devel and git)."
done
[[ -f "$PLUGIN" ]] || die "Der SBC-Codec von PipeWire ist nicht installiert ($PLUGIN)." "PipeWire's SBC codec is not installed ($PLUGIN)."

package="$(pacman -Qqo "$PLUGIN")"
version="$(pacman -Q "$package" | awk '{print $2}')"
[[ "$package" =~ ^[a-z0-9@._+-]+$ && "$version" =~ ^[A-Za-z0-9:._+-]+$ ]] || die "Paketname oder Version nicht lesbar." "Cannot read package name or version."
tag="${version/:/-}"

printf '\n'
say "Installiert: $package $version" "Installed: $package $version"
if grep -qaF -- "$MARKER" "$PLUGIN"; then
    say "Der Fix ist in dieser Installation bereits aktiv. Ein neuer Lauf installiert ihn nur noch einmal." \
        "The fix is already active in this installation. Another run just installs it again."
fi

step "Paketquelle prüfen" "Checking the package source"
git ls-remote --exit-code --tags "$REPO" "refs/tags/$tag" >/dev/null 2>&1 \
    || die "Für $version gibt es in den Arch-Paketquellen kein Tag »$tag« (oder keine Netzverbindung). Erst das System aktualisieren, dann erneut versuchen." \
           "The Arch package sources have no tag »$tag« for $version (or there is no network). Update the system first, then try again."

base="${UTWS_CONTROL_FIX_BASE:-${XDG_CACHE_HOME:-$HOME/.cache}/utws-control/sbc-xq-fix}"
work="$base/$tag"
say "Arbeitsordner: $work" "Working directory: $work"

if ((!assume_yes)); then
    printf '\n'
    if ((german)); then read -r -p "Jetzt starten? [j/N] " answer || answer=""
    else read -r -p "Start now? [y/N] " answer || answer=""; fi
    case "$answer" in
        j|J|y|Y|ja|Ja|yes|Yes) ;;
        *) say "Nichts getan." "Nothing done."; finish 0 ;;
    esac
fi

# Setzt package_file auf das gebaute Paket, wenn es da ist und die Änderung wirklich enthält.
package_file=""
find_built_package() {
    local candidate
    package_file=""
    for candidate in "$work/out/$package-$version-"*.pkg.tar.*; do
        [[ -f "$candidate" && "$candidate" != *.sig ]] || continue
        # Erst in eine Datei entpacken: ein vorzeitig beendetes grep würde die Pipe (pipefail) als Fehler melden.
        bsdtar -xOf "$candidate" "${PLUGIN#/}" > "$work/out/built-plugin.so" 2>/dev/null || continue
        if grep -qaF -- "$MARKER" "$work/out/built-plugin.so"; then package_file="$candidate"; fi
    done
    [[ -n "$package_file" ]]
}

mkdir -p "$work"
if [[ "$mode" == "full" ]] && find_built_package; then
    step "Das Paket ist von einem früheren Lauf schon fertig gebaut – Bauen entfällt" "The package was already built in an earlier run – skipping the build"
else
if [[ ! -f "$work/pipewire/PKGBUILD" ]]; then
    step "Arch-Paketquelle holen ($tag)" "Fetching the Arch package source ($tag)"
    git -c advice.detachedHead=false clone --depth 1 --branch "$tag" "$REPO" "$work/pipewire"
else
    step "Arch-Paketquelle ist schon da ($tag)" "Arch package source is already there ($tag)"
fi
cd "$work/pipewire"
# Frühere Anpassung des PKGBUILD zurücknehmen, damit immer vom Original ausgegangen wird.
git checkout --quiet -- PKGBUILD
head_tag="$(git describe --tags --exact-match 2>/dev/null || true)"
[[ "$head_tag" == "$tag" ]] || die "Der Ordner $work/pipewire steht nicht auf dem Tag $tag." "The folder $work/pipewire is not at tag $tag."

# Zum Bauen braucht es nur die JACK-Header. Die bringt auch pipewire-jack mit; jack2 würde es verdrängen.
if pacman -Qq pipewire-jack >/dev/null 2>&1; then
    sed -i 's/^  jack2$/  pipewire-jack/' PKGBUILD
    if sed -n '/^makedepends=(/,/^)/p' PKGBUILD | grep -qx '  jack2'; then
        die "Die Abhängigkeitsliste von PipeWire sieht anders aus als erwartet; der Build würde pipewire-jack verdrängen." \
            "PipeWire's dependency list looks different than expected; the build would displace pipewire-jack."
    fi
fi

step "PipeWire-Quelltext holen und entpacken (makepkg prüft die Prüfsummen)" "Fetching and extracting the PipeWire source (makepkg verifies the checksums)"
# --cleanbuild: immer von unverändertem Quelltext ausgehen, auch bei einem zweiten Lauf.
makepkg --nobuild --cleanbuild --nodeps

step "Änderung anwenden: SBC-XQ-Bitpool 53" "Applying the change: SBC-XQ bitpool 53"
source_path="$work/pipewire/src/pipewire/$SOURCE_FILE"
patch_source "$source_path" || die "Die Quelle passt nicht zur Änderung. Bitte in der App nach einer neueren Version von UTWS Control sehen." \
                                   "The source does not match the change. Please check for a newer version of UTWS Control."
grep -nF -e "$NEW_441" -e "$NEW_48" -e "$MARKER" "$source_path"

if [[ "$mode" == "prepare" ]]; then
    printf '\n'
    say "Bis hierhin geprüft (--stop-after-patch): Quelle geholt und geändert, nichts gebaut, nichts installiert." \
        "Checked up to here (--stop-after-patch): source fetched and changed, nothing built, nothing installed."
    finish 0
fi

# ------------------------------------------------------------------------------------ Bauen

step "Bauen (makepkg installiert fehlende Build-Abhängigkeiten)" "Building (makepkg installs missing build dependencies)"
mkdir -p "$work/out"
export PKGDEST="$work/out"
packages_before="$(LC_ALL=C pacman -Qq | LC_ALL=C sort)"
# --noextract: den eben geänderten Quelltext verwenden. --nocheck: die Testsuite ändert am Paket nichts.
# Bewusst ohne --rmdeps: makepkg meldet sonst einen fertigen Build als Fehler, wenn das Aufräumen scheitert.
makepkg --noextract --syncdeps --nocheck --force

step "Gebautes Paket prüfen" "Checking the built package"
find_built_package || die "Das gebaute Paket $package $version fehlt oder enthält die Änderung nicht." "The built package $package $version is missing or does not contain the change."
fi
say "In Ordnung: $(basename "$package_file")" "OK: $(basename "$package_file")"

# ------------------------------------------------------------------------------ Installieren

step "Installieren: sudo pacman -U $(basename "$package_file")" "Installing: sudo pacman -U $(basename "$package_file")"
say "Ersetzt wird nur $package $version durch den eigenen Build gleicher Version." "Only $package $version is replaced by the own build of the same version."
sudo pacman -U "$package_file"
installed=1

grep -qaF -- "$MARKER" "$PLUGIN" || die "Nach der Installation fehlt die Kennung in $PLUGIN." "After installing, the marker is missing in $PLUGIN."

state_dir="${XDG_STATE_HOME:-$HOME/.local/state}/utws-control"
mkdir -p "$state_dir"
checksum="$(sha256sum "$PLUGIN" | awk '{print $1}')"
printf '{"package": "%s", "version": "%s", "sha256": "%s", "applied": "%s"}\n' \
    "$package" "$version" "$checksum" "$(date --iso-8601=seconds)" > "$state_dir/sbc-xq-fix.json"

if [[ -n "$packages_before" ]]; then
    mapfile -t added < <(new_packages)
    if ((${#added[@]})); then
        step "Build-Abhängigkeiten wieder entfernen" "Removing the build dependencies again"
        # -u: was inzwischen ein anderes Paket braucht, bleibt. Ein Nein hier ist kein Fehler.
        sudo pacman -Rnu "${added[@]}" || say "Nicht entfernt; später möglich mit: sudo pacman -Rnu ${added[*]}" "Not removed; possible later with: sudo pacman -Rnu ${added[*]}"
    fi
fi

printf '\n\033[1;32m'
say "Fertig: Der SBC-XQ-Fix ist installiert." "Done: the SBC-XQ fix is installed."
printf '\033[0m'
say "Er wirkt, sobald die Audiodienste neu gestartet sind (oder nach Ab- und Anmelden):" "It takes effect once the audio services have been restarted (or after logging out and in):"
echo "    systemctl --user restart pipewire pipewire-pulse wireplumber"
say "Der Ton setzt dabei kurz aus, Bluetooth-Audio verbindet sich neu." "Audio drops out briefly and Bluetooth audio reconnects."
if [[ -t 0 ]]; then
    if ((german)); then read -r -p "Audiodienste jetzt neu starten? [j/N] " answer || answer=""
    else read -r -p "Restart the audio services now? [y/N] " answer || answer=""; fi
    case "$answer" in
        j|J|y|Y|ja|Ja|yes|Yes)
            had_bluetooth=0
            if LC_ALL=C timeout 5 pactl list short sinks 2>/dev/null | grep -q 'bluez_output\.'; then had_bluetooth=1; fi
            if ! restart_audio; then
                say "Der Neustart ist fehlgeschlagen; bitte ab- und wieder anmelden." "Restart failed; please log out and in again."
                finish 1
            fi
            step "Prüfen, ob Ton ankommt" "Checking that audio gets through"
            audio_ok=0
            if check_audio "$had_bluetooth"; then
                audio_ok=1
            else
                say "Zweiter Versuch: Audiodienste noch einmal neu starten." "Second attempt: restarting the audio services again."
                if restart_audio && check_audio "$had_bluetooth"; then audio_ok=1; fi
            fi
            if ((!audio_ok)); then
                printf '\n\033[1;31m'
                say "Seit dem Neustart kommt kein Ton an." "No audio gets through since the restart."
                printf '\033[0m'
                say "Zur Sicherheit kann das Originalpaket zurück; der Fix ist dann wieder entfernt." "To be safe, the original package can be restored; this removes the fix again."
                if ((german)); then read -r -p "Originalpaket wiederherstellen? [J/n] " answer || answer=""
                else read -r -p "Restore the original package? [Y/n] " answer || answer=""; fi
                if [[ "$answer" != [nN]* ]]; then
                    if restore_original && restart_audio && check_audio "$had_bluetooth"; then
                        say "Das Original ist wieder da und der Ton läuft." "The original is back and audio works."
                    else
                        say "Auch mit dem Original kommt kein Ton an, oder das Zurücksetzen schlug fehl. Dann blockiert wahrscheinlich ein anderes Programm: bitte ab- und wieder anmelden." \
                            "Still no audio with the original, or restoring failed. Another program is probably blocking the output: please log out and in again."
                    fi
                fi
                finish 1
            fi
            ;;
    esac
fi
printf '\n'
say "Der Arbeitsordner bleibt für einen späteren Lauf liegen und kann gelöscht werden:" "The working directory is kept for a later run and can be deleted:"
echo "    $base"
finish 0

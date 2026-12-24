#!/usr/bin/env bash
# Build the signed release APK on this Mac (no cloud, the signing key never leaves the Mac).
#
#   bash ipersona/android/build.sh            # → ~/ipersona-data/android/iPersona-<version>.apk
#   bash ipersona/android/build.sh install    # … and install on a USB-connected phone (adb)
#
# Tools (installed 2026-11-18): Java 17 (Homebrew openjdk@17), Gradle 8.11.1 and the Android SDK
# in ~/ipersona-data/tools. Signing key: ~/ipersona-data/android-signing/ipersona.p12 (+ password.env).
set -euo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
T="$HOME/ipersona-data/tools"
export JAVA_HOME="${JAVA_HOME:-/opt/homebrew/opt/openjdk@17}"
export ANDROID_HOME="$T/android-sdk"
GRADLE="$T/gradle-8.11.1/bin/gradle"
SIGN="$HOME/ipersona-data/android-signing"

[[ -x "$GRADLE" ]] || { echo "Gradle missing: $GRADLE"; exit 1; }
[[ -d "$ANDROID_HOME/platforms/android-35" ]] || { echo "Android platform 35 missing in $ANDROID_HOME"; exit 1; }
echo "sdk.dir=$ANDROID_HOME" > "$HERE/local.properties"

cleanup() { rm -f "$HERE/app/release.p12"; }
trap cleanup EXIT
if [[ -f "$SIGN/ipersona.p12" ]]; then
  cp "$SIGN/ipersona.p12" "$HERE/app/release.p12"
  set -a; source "$SIGN/password.env"; set +a
fi
# versionCode must only grow: minutes since 1970 minus 3,000,000 (≈ 26.9 M in Nov 2026, above
# the first build's 26111819; fits an int for thousands of years).
export GITHUB_RUN_NUMBER="${BUILD_NUMBER:-$(( $(date +%s) / 60 - 3000000 ))}"

cd "$HERE"
"$GRADLE" --no-daemon -q assembleRelease
APK=$(ls -t app/build/outputs/apk/release/*.apk | head -1)
OUT="$HOME/ipersona-data/android"; mkdir -p "$OUT"
DEST="$OUT/iPersona-1.0.$GITHUB_RUN_NUMBER.apk"
cp "$APK" "$DEST"
echo "APK: $DEST ($(du -h "$DEST" | cut -f1))"
if [[ "${1:-}" == "install" ]]; then adb install -r "$DEST"; fi

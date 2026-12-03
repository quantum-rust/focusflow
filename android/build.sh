#!/usr/bin/env bash
# Build the FocusFlow kiosk APK inside Docker.
# Output: android/focusflow-kiosk.apk
#
# Different server URL:  KIOSK_URL=http://192.168.1.50:8080 ./build.sh
set -euo pipefail
cd "$(dirname "$0")"

IMAGE=focusflow-kiosk-builder

# Empty build context: the Dockerfile copies nothing in.
docker build -t "$IMAGE" - < Dockerfile.build

# Run as you so build output isn't root-owned. The Gradle cache and the debug
# signing key are kept in this folder, so rebuilds are quick and the APK can be
# installed over the previous one.
docker run --rm \
  --user "$(id -u):$(id -g)" \
  -v "$PWD":/project \
  -e GRADLE_USER_HOME=/project/.gradle-cache \
  -e ANDROID_USER_HOME=/project/.android-user \
  -e HOME=/tmp \
  "$IMAGE" \
  gradle --no-daemon assembleDebug ${KIOSK_URL:+-PkioskUrl="$KIOSK_URL"}

cp app/build/outputs/apk/debug/app-debug.apk focusflow-kiosk.apk
echo "Built $(pwd)/focusflow-kiosk.apk"

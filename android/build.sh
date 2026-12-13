#!/usr/bin/env bash
# Build the FocusFlow Android apps inside Docker.
# Output: android/focusflow-kiosk.apk (tablet) and android/focusflow-admin.apk
# (a parent's phone).
#
# Your CA (both apps trust it, and default to HTTPS):
#   CA_CERT=/path/to/ca.crt ./build.sh      (copied to android/ca/ca.crt, kept)
# Different server URL (both apps):  KIOSK_URL=https://192.168.1.50:8443 ./build.sh
set -euo pipefail
cd "$(dirname "$0")"

IMAGE=focusflow-kiosk-builder

if [ -n "${CA_CERT:-}" ]; then
  mkdir -p ca
  cp "$CA_CERT" ca/ca.crt
  echo "Using CA certificate $CA_CERT (copied to android/ca/ca.crt)"
fi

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
  gradle --no-daemon assembleDebug ${KIOSK_URL:+-PserverUrl="$KIOSK_URL"}

cp app/build/outputs/apk/debug/app-debug.apk focusflow-kiosk.apk
cp admin/build/outputs/apk/debug/admin-debug.apk focusflow-admin.apk
echo "Built $(pwd)/focusflow-kiosk.apk"
echo "Built $(pwd)/focusflow-admin.apk"

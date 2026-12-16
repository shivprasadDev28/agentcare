#!/usr/bin/env bash
cd "$(dirname "$0")/../mobile"
[ -d node_modules ] || npm install
../scripts/adb_reverse.sh || true
npx expo start --localhost --android

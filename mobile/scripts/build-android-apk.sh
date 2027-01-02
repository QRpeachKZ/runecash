#!/usr/bin/env bash
set -euo pipefail

[ -r /etc/profile.d/runecash-toolchain.sh ] && . /etc/profile.d/runecash-toolchain.sh
export CARGO_BUILD_JOBS="${CARGO_BUILD_JOBS:-3}"

BUILD_MODE="debug"
while [ "$#" -gt 0 ]; do
  case "$1" in
    --release)
      BUILD_MODE="release"
      shift
      ;;
    --debug)
      BUILD_MODE="debug"
      shift
      ;;
    -h|--help)
      echo "Usage: build-android-apk.sh [--debug | --release]"
      exit 0
      ;;
    *)
      echo "Unknown option: $1 (expected --debug or --release)" >&2
      exit 2
      ;;
  esac
done

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
MOBILE_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
APP_DIR="$MOBILE_DIR/crates/runecash-app"
DIST_DIR="$MOBILE_DIR/dist"
OUT_APK="$DIST_DIR/runecash-${BUILD_MODE}.apk"
BUILD_DIR="$(mktemp -d "${TMPDIR:-/tmp}/runecash-apk.XXXXXX")"
mkdir -p "$DIST_DIR"
trap 'rm -rf "$BUILD_DIR"' EXIT

ANDROID_HOME="${ANDROID_HOME:-/opt/android-sdk}"
ANDROID_NDK_LATEST_HOME="${ANDROID_NDK_LATEST_HOME:-$ANDROID_HOME/ndk/30.0.16248370}"
KOTLIN_HOME="${KOTLIN_HOME:-/opt/kotlin}"
BUILD_TOOLS="$ANDROID_HOME/build-tools/36.1.0"
ANDROID_JAR="$ANDROID_HOME/platforms/android-35/android.jar"
NDK_BIN="$ANDROID_NDK_LATEST_HOME/toolchains/llvm/prebuilt/linux-x86_64/bin"

export CC_aarch64_linux_android="$NDK_BIN/aarch64-linux-android26-clang"
export AR_aarch64_linux_android="$NDK_BIN/llvm-ar"
export CARGO_TARGET_AARCH64_LINUX_ANDROID_LINKER="$CC_aarch64_linux_android"

# 1. Cross-compile native library (arm64-v8a / API 26)
if [ "$BUILD_MODE" = "release" ]; then
  cargo build --manifest-path "$MOBILE_DIR/Cargo.toml" \
    --release --lib --target aarch64-linux-android -p runecash-app
  SO_SRC="$MOBILE_DIR/target/aarch64-linux-android/release/librunecash_app.so"
else
  cargo build --manifest-path "$MOBILE_DIR/Cargo.toml" \
    --lib --target aarch64-linux-android -p runecash-app
  SO_SRC="$MOBILE_DIR/target/aarch64-linux-android/debug/librunecash_app.so"
fi
[ -f "$SO_SRC" ] || { echo "Missing compiled .so: $SO_SRC" >&2; exit 1; }

# 2. Locate Rune's Kotlin host sources from Cargo git checkout
RUNE_KT_DIR="$(find "${CARGO_HOME:-$HOME/.cargo}/git/checkouts" -path "*/332c602/crates/rune/android/src/main/java/dev/rune" -type d | head -n 1)"
[ -n "$RUNE_KT_DIR" ] && [ -d "$RUNE_KT_DIR" ] || { echo "Could not locate Rune Kotlin host dir for rev 332c602" >&2; exit 1; }

# 3. Link AndroidManifest.xml with aapt2
UNALIGNED="$BUILD_DIR/unaligned.apk"
"$BUILD_TOOLS/aapt2" link \
  -I "$ANDROID_JAR" \
  --manifest "$APP_DIR/android/AndroidManifest.xml" \
  -o "$UNALIGNED"

# 4. Compile Kotlin host + dex with d8 (expect zero warnings with kotlinc 2.2.21)
mkdir -p "$BUILD_DIR/dex" "$BUILD_DIR/stage/lib/arm64-v8a"
"$KOTLIN_HOME/bin/kotlinc" \
  -cp "$ANDROID_JAR" \
  -jvm-target 11 \
  -d "$BUILD_DIR/classes.jar" \
  "$RUNE_KT_DIR"/*.kt

D8_ARGS=(
  --lib "$ANDROID_JAR"
  --min-api 26
  --output "$BUILD_DIR/dex"
)
if [ "$BUILD_MODE" = "release" ]; then
  D8_ARGS=(--release "${D8_ARGS[@]}")
fi
"$BUILD_TOOLS/d8" "${D8_ARGS[@]}" "$BUILD_DIR/classes.jar" "$KOTLIN_HOME/lib/kotlin-stdlib.jar"

# 5. Strip staged .so.
# Note: --release already strips .symtab via [profile.release] (`strip = "symbols"` in
# mobile/Cargo.toml) while preserving dynamic exports like `JNI_OnLoad` in .dynsym;
# `llvm-strip --strip-unneeded` ensures no extra non-dynamic symbols remain on the staged copy.
# --debug keeps target/ unstripped for host symbolication and strips debug sections from the staged copy.
cp "$SO_SRC" "$BUILD_DIR/stage/lib/arm64-v8a/librunecash_app.so"
if [ "$BUILD_MODE" = "release" ]; then
  "$NDK_BIN/llvm-strip" --strip-unneeded "$BUILD_DIR/stage/lib/arm64-v8a/librunecash_app.so"
else
  "$NDK_BIN/llvm-strip" --strip-debug "$BUILD_DIR/stage/lib/arm64-v8a/librunecash_app.so"
fi

# 6. Pack classes*.dex and uncompressed 16 KiB-alignable native .so into unaligned.apk
cp "$BUILD_DIR"/dex/classes*.dex "$BUILD_DIR/stage/"
(
  cd "$BUILD_DIR/stage"
  python3 - "$UNALIGNED" <<'PY'
import glob, sys, zipfile
apk_path = sys.argv[1]
with zipfile.ZipFile(apk_path, "a") as zf:
    for dex in sorted(glob.glob("classes*.dex")):
        zf.write(dex, dex, compress_type=zipfile.ZIP_DEFLATED)
    zf.write(
        "lib/arm64-v8a/librunecash_app.so",
        "lib/arm64-v8a/librunecash_app.so",
        compress_type=zipfile.ZIP_STORED,
    )
PY
)

# 7. Align to 16 KiB page boundary (-P 16 4)
ALIGNED="$BUILD_DIR/aligned.apk"
"$BUILD_TOOLS/zipalign" -f -P 16 4 "$UNALIGNED" "$ALIGNED"

# 8. Sign + verify APK (uses RUNECASH_KEYSTORE when provided, else ephemeral self-signed keystore).
# Passwords are passed strictly via environment variables (env:KS_PASS / env:KEY_PASS), never argv.
if [ -n "${RUNECASH_KEYSTORE:-}" ]; then
  KEYSTORE="$RUNECASH_KEYSTORE"
  export KS_PASS="${RUNECASH_KEYSTORE_PASS:?RUNECASH_KEYSTORE_PASS is required when RUNECASH_KEYSTORE is set}"
  export KEY_PASS="${RUNECASH_KEY_PASS:-$KS_PASS}"
  KEY_ALIAS="${RUNECASH_KEY_ALIAS:-runecash}"
else
  KEYSTORE="$BUILD_DIR/runecash-${BUILD_MODE}.keystore"
  export KS_PASS="android"
  export KEY_PASS="android"
  KEY_ALIAS="runecash${BUILD_MODE}"
  keytool -genkeypair -noprompt \
    -keystore "$KEYSTORE" \
    -storepass:env KS_PASS \
    -keypass:env KEY_PASS \
    -alias "$KEY_ALIAS" \
    -keyalg RSA \
    -keysize 2048 \
    -validity 10000 \
    -dname "CN=RuneCash ${BUILD_MODE}, OU=Mobile, O=RuneCash, L=Local, ST=Local, C=US" \
    >/dev/null 2>&1
fi

"$BUILD_TOOLS/apksigner" sign \
  --ks "$KEYSTORE" \
  --ks-pass env:KS_PASS \
  --key-pass env:KEY_PASS \
  --ks-key-alias "$KEY_ALIAS" \
  --out "$OUT_APK" \
  "$ALIGNED"

"$BUILD_TOOLS/zipalign" -c -P 16 4 "$OUT_APK"
"$BUILD_TOOLS/apksigner" verify --verbose "$OUT_APK" > "$BUILD_DIR/verify.txt"

SIZE_BYTES="$(wc -c < "$OUT_APK")"
printf 'PASS android-apk (%s) %s (%s bytes)\n' "$BUILD_MODE" "$OUT_APK" "$SIZE_BYTES"

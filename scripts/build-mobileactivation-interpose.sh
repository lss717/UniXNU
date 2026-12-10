#!/bin/sh
set -eu

ROOT=$(cd "$(dirname "$0")/.." && pwd)
SDK=${SDKROOT:-$(xcrun --sdk iphoneos --show-sdk-path)}
SOURCE=${1:-"$ROOT/scripts/MobileActivationInterpose.c"}
OUTPUT=${2:-"$ROOT/build/MobileActivationInterpose.dylib"}

mkdir -p "$(dirname "$OUTPUT")"
rm -f "$OUTPUT"
xcrun --sdk iphoneos clang -target arm64-apple-ios17.0 -isysroot "$SDK" \
	-dynamiclib -fPIC -fobjc-arc -Wall -Wextra -Werror -O2 \
	-Wl,-platform_version,ios,17.0,17.0 -Wl,-undefined,dynamic_lookup \
	-install_name /private/var/ngpu/lib/MobileActivationInterpose.dylib \
	"$SOURCE" -o "$OUTPUT"
/usr/bin/codesign --force --sign - "$OUTPUT"
/usr/bin/codesign --verify --strict --verbose=2 "$OUTPUT"
shasum -a 256 "$OUTPUT"

#!/usr/bin/env bash
set +e
mkdir -p logs
export HOMEBREW_NO_AUTO_UPDATE=1 HOMEBREW_NO_INSTALL_CLEANUP=1 HOMEBREW_NO_ANALYTICS=1
brew install ninja llvm libarchive pkg-config go > logs/brew.log 2>&1; echo "brew rc=$?"
python3 -m venv "$RUNNER_TEMP/bt"
"$RUNNER_TEMP/bt/bin/pip" install -q meson
echo "$RUNNER_TEMP/bt/bin" >> "$GITHUB_PATH"
echo "$(brew --prefix llvm)/bin" >> "$GITHUB_PATH"
gem install --user-install xcodeproj --no-document > logs/gem.log 2>&1; echo "gem rc=$?"
cp -n upstream/src/ios/Configs/ProviderCustomization.xcconfig.example upstream/src/ios/Configs/ProviderCustomization.xcconfig 2>/dev/null
echo "xcconfig rc=$?"

# Hook 引擎模板源码的字面量必须先修好，install_reverse_runtime 才能编出 dylib
python3 kit/build/fix_fuckengine.py --repo kit > logs/fix-fuckengine.log 2>&1
echo "fix-fuckengine rc=$?"; tail -n 5 logs/fix-fuckengine.log

SDKVER=$(xcrun --sdk iphoneos --show-sdk-version 2>/dev/null)
SDKMAJ=$(printf '%s' "$SDKVER" | cut -d. -f1)
echo "iphoneos SDK=$SDKVER major=${SDKMAJ:-unknown}"
if [ -n "$SDKMAJ" ] && [ "$SDKMAJ" -ge 26 ] 2>/dev/null; then
  echo "modern SDK: upstream Liquid Glass and iOS 26 APIs are compiled as is"
else
  python3 kit/build/strip_glass.py upstream > logs/strip-glass.log 2>&1; tail -3 logs/strip-glass.log
  D=upstream/src/ios/iSH/Terminal/ModKit/MMKIOS26Shim.swift
  mkdir -p "$(dirname "$D")"; cp kit/build/MMKIOS26Shim.swift "$D"
  echo "shim=$(wc -c < "$D" | tr -d ' ')"
  python3 kit/build/patch_ios26_apis.py --upstream upstream > logs/patch-ios26.log 2>&1
  echo "patch-ios26 rc=$?"; tail -n 8 logs/patch-ios26.log
  python3 kit/build/patch_ios18_healthkit.py upstream > logs/patch-healthkit.log 2>&1
  echo "patch-healthkit rc=$?"; tail -n 4 logs/patch-healthkit.log
fi
git -C upstream rev-parse HEAD > logs/upstream-sha.txt
echo "toolchain ok"
exit 0

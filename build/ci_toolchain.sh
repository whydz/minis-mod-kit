#!/usr/bin/env bash
set +e
mkdir -p logs
export HOMEBREW_NO_AUTO_UPDATE=1 HOMEBREW_NO_INSTALL_CLEANUP=1 HOMEBREW_NO_ANALYTICS=1
export HOMEBREW_NO_ENV_HINTS=1
export HOMEBREW_CURL_RETRIES=3

# brew 是这一步唯一会无限挂住的操作：网络卡住时 curl 不返回，整步卡死。
# 每个包单独限时，失败就记日志继续——缺 go 时 rclone 那步已有兜底。
install_pkg() {
  name="$1"
  if brew list --formula "$name" >/dev/null 2>&1; then
    echo "$name already installed"
    return 0
  fi
  echo "installing $name"
  timeout 420 brew install "$name" >> logs/brew.log 2>&1
  rc=$?
  if [ "$rc" -eq 124 ]; then
    echo "::warning::brew install $name timed out (420s), continuing"
  elif [ "$rc" -ne 0 ]; then
    echo "::warning::brew install $name exit=$rc, continuing"
  fi
  return 0
}

for pkg in ninja llvm libarchive pkg-config go; do
  install_pkg "$pkg"
done
echo "brew phase done"

# iSH 的 libapps 子模块必须在 build_ish.sh 之前拉好：那一步用的是
# `git submodule update --init --recursive`，本身没有超时保护，网络卡住
# 就会挂到 job 上限（run 56 卡了 132 分钟）。这里预拉并限时 300 秒，
# 拉成功了 build_ish.sh 里的判断就直接跳过，拉不动也不拖住整轮。
if [ -d upstream/deps/ish ]; then
  ( cd upstream/deps/ish && timeout 300 git submodule update --init --recursive ) \
    > logs/submodule.log 2>&1
  echo "submodule rc=$?"
  tail -n 5 logs/submodule.log
fi

# git 子模块走 HTTPS：网络卡住时 git 会无限等待。
# 低于 1KB/s 持续 30 秒即中止，让失败快速暴露而不是挂死。
git config --global http.lowSpeedLimit 1000
git config --global http.lowSpeedTime 30
git config --global http.postBuffer 524288000

python3 -m venv "$RUNNER_TEMP/bt" > logs/venv.log 2>&1
"$RUNNER_TEMP/bt/bin/pip" install -q meson >> logs/venv.log 2>&1; echo "meson rc=$?"
echo "$RUNNER_TEMP/bt/bin" >> "$GITHUB_PATH"
LLVMBIN="$(brew --prefix llvm 2>/dev/null)/bin"
if [ -d "$LLVMBIN" ]; then echo "$LLVMBIN" >> "$GITHUB_PATH"; fi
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

#!/usr/bin/env bash
set +e
mkdir -p logs
export HOMEBREW_NO_AUTO_UPDATE=1 HOMEBREW_NO_INSTALL_CLEANUP=1 HOMEBREW_NO_ANALYTICS=1
export HOMEBREW_NO_ENV_HINTS=1
export HOMEBREW_CURL_RETRIES=3

# macOS 不带 GNU coreutils，`timeout` 命令不存在（run 57 三个 brew 包全 exit=127）。
# 用纯 bash 后台进程 + 轮询实现同等效果，bash 3.2 也能跑。
run_limited() {
  limit="$1"; shift
  "$@" >> logs/brew.log 2>&1 &
  child=$!
  (
    i=0
    while kill -0 "$child" 2>/dev/null; do
      if [ "$i" -ge "$limit" ]; then
        kill -9 "$child" 2>/dev/null
        exit 0
      fi
      sleep 1
      i=$((i + 1))
    done
  ) &
  watcher=$!
  wait "$child" 2>/dev/null
  rc=$?
  kill -9 "$watcher" 2>/dev/null
  wait "$watcher" 2>/dev/null
  return $rc
}

install_pkg() {
  name="$1"
  if brew list --formula "$name" >/dev/null 2>&1; then
    echo "$name already installed"
    return 0
  fi
  echo "installing $name"
  run_limited 420 brew install "$name"
  rc=$?
  if [ "$rc" -ne 0 ]; then
    echo "::warning::brew install $name exit=$rc, retrying once"
    run_limited 420 brew install "$name"
    rc=$?
  fi
  if [ "$rc" -ne 0 ]; then
    echo "::warning::brew install $name unavailable after retry"
  fi
  return 0
}

for pkg in ninja llvm libarchive pkg-config go; do
  install_pkg "$pkg"
done
echo "brew phase done"

# 缺 llvm / libarchive / go 会让 iSH、rootfs、rclone 依次失败，最终
# Rclone.xcframework 缺失让 xcodebuild 在配置阶段就挂（run 57 即如此）。
# 与其跑 20 分钟才发现，不如在这里直接红。
missing=""
for pkg in llvm libarchive go; do
  brew list --formula "$pkg" >/dev/null 2>&1 || missing="$missing $pkg"
done
if [ -n "$missing" ]; then
  echo "::error::toolchain incomplete, missing:$missing"
  tail -n 40 logs/brew.log
  exit 1
fi
echo "critical deps present"

# iSH 的 libapps 子模块必须在 build_ish.sh 之前拉好：那一步用的是
# `git submodule update --init --recursive`，本身没有超时保护，网络卡住
# 就会挂到 job 上限（run 56 卡了 132 分钟）。
if [ -d upstream/deps/ish ]; then
  run_limited 300 git -C upstream/deps/ish submodule update --init --recursive
  echo "submodule rc=$?"
  tail -n 5 logs/brew.log
fi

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

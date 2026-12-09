#!/usr/bin/env bash
# ci_toolchain.sh — build-latest.yml 的 "Toolchain and provenance" 步骤体。
#
# 从 YAML 内联搬到独立脚本的原因：
#   1. GitHub 的 `shell: bash` 会以 `bash -e -o pipefail` 启动，脚本内
#      `set -uo pipefail` 不会关闭 -e，任何一条命令失败都会立刻中止整步
#      （实测表现为 exit 143 / SIGTERM）。这里显式 `set +e`。
#   2. 调整依赖列表不必重推 15 KB 的 workflow。
#
# 约定：本脚本**永不**以非零码退出。缺少的依赖只打 warning，交给后续
# 步骤自己降级，避免一个装不上的工具把整条流水线堵死。

set +e +o pipefail

mkdir -p logs
LOG=logs/toolchain.log
: > "$LOG"

say() { printf '%s\n' "$*" | tee -a "$LOG"; }

warn_block() {
    local prefix="$1" lines="${2:-25}"
    tail -n "$lines" "$LOG" | sed 's/%/%25/g; s/\r//g' |
        while IFS= read -r line; do printf '::warning::%s: %s\n' "$prefix" "$line"; done
}

say "== runner =="
sw_vers 2>&1 | tee -a "$LOG"
uname -m | tee -a "$LOG"
df -h / | tee -a "$LOG"

say "== xcodebuild =="
xcodebuild -version > logs/xcode.txt 2>&1
say "xcodebuild rc=$?"

say "== provenance =="
git -C upstream rev-parse HEAD > logs/upstream-sha.txt 2>&1
say "upstream sha rc=$?"
git -C kit rev-parse HEAD > logs/kit-sha.txt 2>&1
say "kit sha rc=$?"

say "== brew install =="
brew --version 2>&1 | head -2 | tee -a "$LOG"
brew install ninja llvm libarchive pkg-config go >> "$LOG" 2>&1
brew_rc=$?
say "brew install rc=$brew_rc"
if [ "$brew_rc" -ne 0 ]; then
    warn_block brew 30
fi

say "== python venv + meson =="
python3 -m venv "$RUNNER_TEMP/build-tools" >> "$LOG" 2>&1
venv_rc=$?
say "venv rc=$venv_rc"
if [ "$venv_rc" -eq 0 ]; then
    "$RUNNER_TEMP/build-tools/bin/pip" install --disable-pip-version-check meson >> "$LOG" 2>&1
    pip_rc=$?
    say "pip meson rc=$pip_rc"
    [ "$pip_rc" -ne 0 ] && warn_block pip 20
    echo "$RUNNER_TEMP/build-tools/bin" >> "$GITHUB_PATH"
else
    warn "venv 失败，meson 将不可用"
fi

LLVM_PREFIX="$(brew --prefix llvm 2>/dev/null)"
if [ -n "$LLVM_PREFIX" ] && [ -d "$LLVM_PREFIX/bin" ]; then
    echo "$LLVM_PREFIX/bin" >> "$GITHUB_PATH"
    say "llvm prefix: $LLVM_PREFIX"
else
    warn "llvm 未安装，PATH 不加 llvm"
fi

say "== xcodeproj gem =="
gem install --user-install xcodeproj --no-document >> "$LOG" 2>&1
gem_rc=$?
say "gem rc=$gem_rc"
if [ "$gem_rc" -ne 0 ]; then
    warn_block gem 20
    GEM_BIN="$(ruby -e 'print Gem.user_dir' 2>/dev/null)/bin"
    [ -d "$GEM_BIN" ] && echo "$GEM_BIN" >> "$GITHUB_PATH"
fi

say "== provider config =="
if cp upstream/src/ios/Configs/ProviderCustomization.xcconfig.example \
      upstream/src/ios/Configs/ProviderCustomization.xcconfig 2>>"$LOG"; then
    say "xcconfig 复制成功"
else
    say "xcconfig 示例缺失（非阻断）"
fi

say "== 关键工具在位情况 =="
for tool in ninja pkg-config meson go clang; do
    if command -v "$tool" >/dev/null 2>&1; then
        say "  $tool: $(command -v "$tool")"
    else
        say "  $tool: 缺失"
    fi
done

say "toolchain done"
exit 0

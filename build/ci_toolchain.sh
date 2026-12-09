#!/usr/bin/env bash
# 依赖与工具链准备 —— 由 build-latest.yml 的 "Toolchain and provenance" 调用。
#
# 关键点：GitHub 的 `shell: bash` 以 `bash -e -o pipefail` 运行，脚本里写
# `set -uo pipefail` 并不能关掉 -e，任何一条命令失败都会让整步中止。
# 这里显式 `set +e`，逐条记录 rc，全部降级为 warning，保证这一步永远成功。

set +e +o pipefail
set -u

say() { printf '\n==> %s\n' "$*"; }
rc_of() { printf '    rc=%s\n' "$1"; }

mkdir -p logs
BREW_LOG=logs/brew-install.log
: > "$BREW_LOG"

export HOMEBREW_NO_AUTO_UPDATE=1
export HOMEBREW_NO_INSTALL_CLEANUP=1
export HOMEBREW_NO_ANALYTICS=1
export HOMEBREW_NO_ENV_HINTS=1
export HOMEBREW_NO_INSTALLED_DEPENDENTS_CHECK=1

say "环境"
{
  sw_vers
  xcodebuild -version
  echo "swift: $(swift --version 2>&1 | head -2)"
  echo "clang: $(clang --version | head -1)"
  echo "brew:  $(brew --version | head -1)"
} 2>&1

say "brew 依赖（关闭自动更新，逐条容错）"
BREW_PKGS=(
  autoconf automake libtool pkg-config
  ninja meson
  libarchive libpng libiconv
  gmp mpfr isl
  cmake
)
for pkg in "${BREW_PKGS[@]}"; do
  if brew list --versions "$pkg" >/dev/null 2>&1; then
    printf '    %-16s 已安装\n' "$pkg"
    continue
  fi
  printf '    安装 %-16s ... ' "$pkg"
  out=$(brew install "$pkg" 2>&1)
  rc=$?
  printf 'rc=%s\n' "$rc"
  printf '%s\n' "$out" >> "$BREW_LOG"
  if [ "$rc" -ne 0 ]; then
    printf '::warning::brew install %s 失败（非阻断）\n' "$pkg"
    printf '%s\n' "$out" | tail -5
  fi
done

say "brew 依赖树收尾（llvm / go 体积大，单独计时）"
for pkg in llvm go; do
  if brew list --versions "$pkg" >/dev/null 2>&1; then
    printf '    %-6s 已安装\n' "$pkg"
    continue
  fi
  start=$SECONDS
  printf '    安装 %-6s ... ' "$pkg"
  out=$(brew install "$pkg" 2>&1)
  rc=$?
  printf 'rc=%s 用时 %ss\n' "$rc" "$((SECONDS - start))"
  printf '%s\n' "$out" >> "$BREW_LOG"
  if [ "$rc" -ne 0 ]; then
    printf '::warning::brew install %s 失败（非阻断）\n' "$pkg"
    printf '%s\n' "$out" | tail -5
  fi
done

say "python / ruby 侧依赖（失败仅告警）"
python3 -m pip install --quiet --user pyyaml 2>&1 | tail -3 || \
  printf '::warning::pyyaml 安装失败（非阻断）\n'
ruby -e 'require "xcodeproj"' 2>/dev/null || \
  gem install --no-document xcodeproj 2>&1 | tail -3 || \
  printf '::warning::xcodeproj 安装失败（非阻断）\n'

say "Liquid Glass 编译期垫片"
SHIM_DEST=upstream/src/ios/iSH/Terminal/ModKit/MMKIOS26Compat.swift
if [ -f kit/build/MMKIOS26Compat.swift ]; then
  mkdir -p "$(dirname "$SHIM_DEST")"
  if cp kit/build/MMKIOS26Compat.swift "$SHIM_DEST"; then
    printf '    已投放 %s（%s 字节）\n' "$SHIM_DEST" "$(wc -c < "$SHIM_DEST" | tr -d ' ')"
  else
    printf '::error::垫片投放失败\n'
  fi
else
  printf '::warning::kit/build/MMKIOS26Compat.swift 不存在\n'
fi

say "关键工具自检"
for tool in clang clang++ make cmake ninja meson pkg-config python3 git zip tar shasum; do
  if command -v "$tool" >/dev/null 2>&1; then
    printf '    %-12s %s\n' "$tool" "$(command -v "$tool")"
  else
    printf '    %-12s 缺失\n' "$tool"
  fi
done

say "toolchain done"
exit 0
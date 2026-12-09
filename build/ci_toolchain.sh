#!/usr/bin/env bash
# 工具链准备：brew 依赖 + Liquid Glass 垫片投放。本步永不失败。
set +e
mkdir -p logs
say() { printf '\n==> %s\n' "$*"; }

export HOMEBREW_NO_AUTO_UPDATE=1
export HOMEBREW_NO_INSTALL_CLEANUP=1
export HOMEBREW_NO_ANALYTICS=1
export HOMEBREW_NO_ENV_HINTS=1
export HOMEBREW_NO_INSTALLED_DEPENDENTS_CHECK=1

say "环境"
sw_vers
xcodebuild -version 2>&1 | head -2
brew --version | head -1

say "brew 依赖（一条命令装齐，避免逐个 formula 触发元数据刷新）"
brew install ninja llvm libarchive pkg-config go 2>&1 | tee logs/brew.log | tail -4
rc=${PIPESTATUS[0]}
printf '    brew rc=%s\n' "$rc"
if [ "$rc" -ne 0 ]; then
  printf '::warning::brew rc=%s，重试关键三项\n' "$rc"
  brew install ninja libarchive pkg-config 2>&1 | tee -a logs/brew.log | tail -3
fi

say "工具自检"
for t in clang make ninja meson pkg-config python3 git zip shasum; do
  printf '    %-14s %s\n' "$t" "$(command -v "$t" || echo 缺失)"
done

say "Liquid Glass 垫片"
D=upstream/src/ios/iSH/Terminal/ModKit/MMKIOS26Compat.swift
mkdir -p "$(dirname "$D")"
if cp kit/build/MMKIOS26Compat.swift "$D"; then
  printf '    已投放 %s 字节\n' "$(wc -c < "$D" | tr -d ' ')"
else
  printf '::error::垫片投放失败\n'
fi

say done
exit 0

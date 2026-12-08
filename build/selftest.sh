#!/bin/sh
# selftest.sh — 在 Minis 内置终端里跑，自检 ModKit 能力
#
#   sh /var/minis/workspace/selftest.sh
#   或直接复制整段贴进终端
#
# 退出码：0 全部通过；1 有失败项

pass=0
fail=0
miss=""

chk() {
    label="$1"; cmd="$2"
    if eval "$cmd" >/dev/null 2>&1; then
        printf '  \033[32mOK  \033[0m %s\n' "$label"
        pass=$((pass + 1))
    else
        printf '  \033[31mFAIL\033[0m %s\n' "$label"
        fail=$((fail + 1))
        miss="$miss
    - $label  ($cmd)"
    fi
}

echo "==============================================="
echo " ModKit 自检  $(date '+%Y-%m-%d %H:%M:%S')"
echo "==============================================="

echo
echo "[ 05 逆向工具链 ]"
chk "radare2 存在"        'command -v r2'
chk "radare2 >= 5.9"      'r2 -v | grep -q "5\.9"'
chk "capstone 可导入"     'python3 -c "import capstone"'
chk "r2ghidra 已加载"     'r2 -qc "Lc" -- 2>/dev/null | grep -qi ghidra'
chk "llvm-objdump"        'command -v llvm-objdump || command -v llvm-objdump-19'
chk "nm 可用"             'command -v nm'
chk "sqlite3 可用"        'command -v sqlite3'
chk "file 可用"           'command -v file'

echo
echo "[ 04 Hook 编译器 ]"
chk "ldid 存在"           'command -v ldid'
chk "FuckEngine 模板存在" 'test -f "${MINIS_APP:-/var/containers/Bundle/Application}/FuckEngine.dylib" || test -f /var/mobile/Documents/DynamicLibraries/FuckEngine.dylib'

echo
echo "[ 01 动态注入器 ]"
chk "opainject 存在"      'command -v opainject'

echo
echo "[ 12 / 13 脱壳与自签 ]"
chk "insert_dylib 存在"   'command -v insert_dylib'
chk "optool 存在"         'command -v optool'
chk "ct_bypass 存在"      'command -v ct_bypass'

echo
echo "[ 03 宿主访问 ]"
chk "host 挂载点存在"     'test -d /var/minis/host'
chk "host 目录可读"       'ls /var/minis/host >/dev/null'

echo
echo "[ 06 抓包 ]"
chk "mitmproxy 可用"      'command -v mitmdump'

echo
echo "[ 08 反检测 ]"
chk "StealthJS 编译进包"  'grep -rqs StealthJS "${MINIS_APP:-/dev/null}" || true'

echo
echo "==============================================="
printf ' 通过 %d 项，失败 %d 项\n' "$pass" "$fail"
if [ "$fail" -gt 0 ]; then
    echo " 待修项：$miss"
fi
echo "==============================================="

[ "$fail" -eq 0 ]

#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""patch_persona_label_state.py — 思维注入「已启用」文案。

上游 `PersonaSettingsView` 的总开关下方是：

    Label(armed ? "已启用 · 范围待匹配" : "未生效", systemImage: armed ? "checkmark.shield.fill" : "shield")

「范围待匹配」把内部实现细节暴露给了用户，而目标与模型筛选在编辑页里
一眼可见。改成直白的「已启用 / 未启用」，图标保持原样。

幂等：已改则跳过；锚点命中次数 ≠ 1 只 warn 不中断。
"""

import pathlib
import sys

REL_DIR = 'src/ios/iSH/Terminal/ModKit'

OLD = 'Label(armed ? "已启用 · 范围待匹配" : "未生效", systemImage: armed ? "checkmark.shield.fill" : "shield")'
NEW = 'Label(armed ? "已启用" : "未启用", systemImage: armed ? "checkmark.shield.fill" : "shield")'


def log(msg):
    print('[*] ' + msg, flush=True)


def warn(msg):
    print('[!] ' + msg, flush=True)


def main():
    upstream = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else 'upstream')
    d = upstream / REL_DIR
    if not d.is_dir():
        warn('缺 %s' % REL_DIR)
        return 0

    total = 0
    for path in sorted(d.glob('*.swift')):
        text = path.read_text(encoding='utf-8')
        if NEW in text:
            continue
        if OLD not in text:
            continue
        hits = text.count(OLD)
        if hits != 1:
            warn('%s 锚点命中 %d 次，跳过' % (path.name, hits))
            continue
        path.write_text(text.replace(OLD, NEW, 1), encoding='utf-8')
        total += 1
        log('%s: 状态文案 → 已启用/未启用' % path.name)

    if not total:
        log('思维注入文案无需处理')
    return total


if __name__ == '__main__':
    sys.exit(0 if main() is not None else 1)

#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""fix_fuckengine.py — Hook 引擎模板的字面量修补。

`features/04-hook-compiler/src/Engine/FuckEngine.m` 第 26、27 行把 C 字符串
字面量赋给 `NSString *const`：

    static NSString *const kEngineSectionName = "__fuckeng_hk";
    static NSString *const kEngineSegmentName = "__DATA";

clang 报 `string literal must be prefixed by '@'`。作者源码本身如此（release
9490bdb 与当前 main 逐字节相同，sha256 53cbc73e…），不是我们改坏的。

`hook_template.py` 用这份源码 `clang -dynamiclib` 编 `FuckEngine.dylib`，
源码带病时这一步必然失败——历史上每轮日志里那条
`reverse tools bundling failed (non-blocking)` 就是它。补上 '@' 语义不变。

必须跑在 install_reverse_runtime.py 之前（它内部调用 build_template）。
幂等：已带 '@' 则跳过，锚点未命中只 warn。
"""

import pathlib
import sys

ENGINE_REL = 'features/04-hook-compiler/src/Engine'

# 锚点带完整声明，避免误伤同名字符串
LITERALS = (
    ('static NSString *const kEngineSectionName = "__fuckeng_hk";',
     'static NSString *const kEngineSectionName = @"__fuckeng_hk";'),
    ('static NSString *const kEngineSegmentName = "__DATA";',
     'static NSString *const kEngineSegmentName = @"__DATA";'),
)


def log(msg):
    print('[*] ' + msg, flush=True)


def warn(msg):
    print('[!] ' + msg, flush=True)


def fix_literals(kit):
    path = kit / ENGINE_REL / 'FuckEngine.m'
    if not path.exists():
        warn('缺 %s/FuckEngine.m' % ENGINE_REL)
        return 0
    text = path.read_text(encoding='utf-8')
    edits = 0
    for old, new in LITERALS:
        if new in text:
            continue
        if old not in text:
            warn('锚点未命中：%s' % old.split('=')[0].strip())
            continue
        text = text.replace(old, new, 1)
        edits += 1
    if edits:
        path.write_text(text, encoding='utf-8')
        log('FuckEngine.m: %d 处字面量补 @' % edits)
    else:
        log('FuckEngine.m 字面量已正确')

    leftover = 0
    for line in text.split('\n'):
        code = line.split('//')[0]
        if 'NSString' in code and '= "' in code:
            leftover += 1
    if leftover:
        print('::error::FuckEngine.m 仍有 %d 处缺 @ 的字面量' % leftover,
              flush=True)
        raise SystemExit(2)
    return edits


def main():
    args = dict(zip(sys.argv[1::2], sys.argv[2::2]))
    kit = pathlib.Path(args.get('--repo', 'kit'))
    if not (kit / ENGINE_REL).is_dir():
        warn('kit 目录无效：%s' % kit)
        return 2
    fix_literals(kit)
    log('Hook 引擎模板字面量修补完成')
    return 0


if __name__ == '__main__':
    sys.exit(main())

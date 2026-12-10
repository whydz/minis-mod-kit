#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""patch_ios18_healthkit.py — 让 HealthKit offload 在 iOS 18 SDK 下编译。

`NativeOffloads/HealthKitOffload.m` 第 2569–2572 行在 `@available(iOS 26.2, *)`
块里引用 `HKCategoryTypeIdentifierHypertensionEvent`：

    if (@available(iOS 26.2, *)) {
        table[@"hypertension-event"] = Cat(HKCategoryTypeIdentifierHypertensionEvent, ...);
    }

和 Swift 侧一样，`@available` 只是运行期检查，编译期仍要求符号存在于 SDK。
Xcode 16 / iOS 18 SDK 里没有这个标识符，clang 报

    error: use of undeclared identifier 'HKCategoryTypeIdentifierHypertensionEvent'

对照：同仓库 `AlarmOffload.m` 的 iOS 26 代码全部包在
`#if __IPHONE_OS_VERSION_MAX_ALLOWED >= 260000` 里，所以它在旧 SDK 下能过。
HealthKitOffload 缺这层编译期守卫，是上游自身的疏漏。

修法：把这一块整体包进同样的版本宏。SDK ≥ 26.2 时行为完全不变；
旧 SDK 下整块不参与编译，运行期本来也进不去。

幂等：已含守卫则跳过；锚点命中次数 ≠ 1 只 warn 不中断。
"""

import pathlib
import sys

REL = 'src/ios/NativeOffloads/HealthKitOffload.m'

GUARD_OPEN = '#if __IPHONE_OS_VERSION_MAX_ALLOWED >= 260200'
GUARD_CLOSE = '#endif // __IPHONE_OS_VERSION_MAX_ALLOWED >= 260200'

OLD = (
    '        if (@available(iOS 26.2, *)) {\n'
    '            table[@"hypertension-event"]        = Cat(HKCategoryTypeIdentifierHypertensionEvent, @"cardio-event", NO, nil,\n'
    '                                        @"Hypertension notification — iOS 26.2+.");\n'
    '        }\n'
)

NEW = (
    '        // [modkit-ios18] HypertensionEvent needs the iOS 26.2 SDK; the\n'
    '        // `@available` above only guards the runtime.\n'
    '        ' + GUARD_OPEN + '\n'
    '        if (@available(iOS 26.2, *)) {\n'
    '            table[@"hypertension-event"]        = Cat(HKCategoryTypeIdentifierHypertensionEvent, @"cardio-event", NO, nil,\n'
    '                                        @"Hypertension notification — iOS 26.2+.");\n'
    '        }\n'
    '        ' + GUARD_CLOSE + '\n'
)


def log(msg):
    print('[*] ' + msg, flush=True)


def warn(msg):
    print('[!] ' + msg, flush=True)


def main():
    upstream = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else 'upstream')
    path = upstream / REL
    if not path.exists():
        warn('缺 %s' % REL)
        return 0

    text = path.read_text(encoding='utf-8')
    if GUARD_OPEN in text:
        log('HealthKitOffload.m 已守卫')
        return 0

    hits = text.count(OLD)
    if hits != 1:
        warn('锚点命中 %d 次，跳过' % hits)
        return 0

    text = text.replace(OLD, NEW, 1)
    path.write_text(text, encoding='utf-8')
    log('HealthKitOffload.m: hypertension-event 包进版本宏')

    lines = text.split('\n')
    depth = 0
    ranges = []
    start = None
    for i, line in enumerate(lines, 1):
        s = line.strip()
        if s.startswith('#if') and '260200' in s:
            start = i
            depth = 0
        if start:
            if s.startswith('#if'):
                depth += 1
            elif s.startswith('#endif'):
                depth -= 1
                if depth == 0:
                    ranges.append((start, i))
                    start = None
    unguarded = []
    for i, line in enumerate(lines, 1):
        code = line.split('//')[0]
        if '@available(iOS 26' in code:
            if not any(a <= i <= b for a, b in ranges):
                unguarded.append(i)
    if unguarded:
        print('::error::HealthKitOffload.m 仍有未守卫的 iOS 26 块，行 %s'
              % unguarded, flush=True)
        raise SystemExit(2)
    log('HealthKitOffload.m iOS 26 块全部在版本宏内')
    return 0


if __name__ == '__main__':
    sys.exit(main())

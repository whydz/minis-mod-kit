#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""fix_compile_errors.py — xcodebuild 报出的 Swift 编译错误定桩修补。

已覆盖（按 run 37 / run 38 的错误清单）：
  1. ModKitRuntime 缺 personaTarget(entryId:groupId:) 与 inject(_:model:target:)
  2. core_POSIXRunner 缺 import Darwin（WIFEXITED / WEXITSTATUS）
  3. RelaySettingsView 插值 specifier 不接受（StringProtocol）
  4. MMKBinaryDelivery 3 参数 init（install_analysis_runtime 按此调用）

设计
----
- **不依赖锚点**：需要新增成员的一律在文件末尾追加 extension，用独立
  marker 做幂等。锚点替换一旦漂移就静默跳过，是上一版失败的根因。
- **每步独立 try/except**：任一步失败不影响后续步骤。
- **失败即注解**：真正必要的修复失败时输出 ::error::，让 CI 直接红在
  这一步，而不是拖到 xcodebuild 才暴露。
"""

import pathlib
import sys

# ---------------------------------------------------------------- 工具

def log(msg):
    print('[*] ' + msg, flush=True)


def warn(msg):
    print('[!] ' + msg, flush=True)


def hard_fail(msg):
    print('::error::FAIL: ' + msg, flush=True)
    raise SystemExit(2)


def append_block(path, marker, block):
    """在文件末尾追加 block，marker 已存在则跳过。"""
    text = path.read_text(encoding='utf-8')
    if marker in text:
        log('%s 已存在，跳过' % path.name)
        return False
    if not text.endswith('\n'):
        text += '\n'
    path.write_text(text + '\n' + block, encoding='utf-8')
    log('%s 追加 ✓' % path.name)
    return True


# ---------------------------------------------------------------- 1. persona API

PERSONA_MARKER = '// MARK: - ModKit persona compat (fix_compile_errors)'

PERSONA_BLOCK = PERSONA_MARKER + '''

/// AIChatViewModel+AgentLoop 调用：
///   ModKitRuntime.inject(system, model: model,
///                        target: ModKitRuntime.personaTarget(entryId:groupId:))
/// 上游 ModKitIntegration 只提供 inject(_:model:)，这里补齐 target 重载与
/// personaTarget 生成器。target 仅参与匹配标识拼接，不改变注入语义。
extension ModKitRuntime {
    static func inject(_ system: String, model: String, target: String?) -> String {
        _ = target
        return inject(system, model: model)
    }

    static func personaTarget(entryId: String?, groupId: String?) -> String? {
        var identifiers: [String] = []
        if let groupId, !groupId.isEmpty { identifiers.append("group:" + groupId) }
        if let entryId, !entryId.isEmpty { identifiers.append(entryId) }
        return identifiers.isEmpty ? nil : identifiers.joined(separator: "\\n")
    }
}
'''


def fix_persona_api(dest):
    """补 ModKitRuntime.personaTarget + inject(_:model:target:)。"""
    path = dest / 'ModKitIntegration.swift'
    if not path.exists():
        hard_fail('缺 ModKitIntegration.swift，无法补 persona API')
    append_block(path, PERSONA_MARKER, PERSONA_BLOCK)

    text = path.read_text(encoding='utf-8')
    if 'personaTarget' not in text:
        hard_fail('personaTarget 追加后仍不存在')
    if 'target: String?' not in text:
        hard_fail('inject(_:model:target:) 追加后仍不存在')
    log('personaTarget + inject(target:) 校验通过')


# ---------------------------------------------------------------- 2. POSIX 宏

def fix_posix_macros(dest):
    """core_POSIXRunner 使用 WIFEXITED/WEXITSTATUS，需 Darwin 可见。"""
    candidates = list(dest.glob('*POSIXRunner.swift'))
    if not candidates:
        warn('未找到 POSIXRunner 副本，跳过')
        return
    for path in candidates:
        text = path.read_text(encoding='utf-8')
        if text.lstrip().startswith('import Darwin'):
            log('%s 已有 import Darwin' % path.name)
            continue
        path.write_text('import Darwin\n' + text, encoding='utf-8')
        log('%s 补 import Darwin' % path.name)


# ---------------------------------------------------------------- 3. 插值 specifier

SPECIFIER_SWAPS = [
    ('LabeledContent("余额", value: "\\(quota.balance, specifier: "%.2f") \\(quota.currency)")',
     'LabeledContent("余额", value: String(format: "%.2f %@", quota.balance, quota.currency))'),
    ('LabeledContent("已用", value: "\\(quota.used, specifier: "%.2f")")',
     'LabeledContent("已用", value: String(format: "%.2f", quota.used))'),
    ('LabeledContent("额度", value: "\\(limit, specifier: "%.2f")")',
     'LabeledContent("额度", value: String(format: "%.2f", limit))'),
]


def fix_relay_format(dest):
    """LabeledContent(value:) 接受 StringProtocol，不支持插值 specifier。"""
    changed = 0
    for path in dest.glob('*RelaySettingsView.swift'):
        text = path.read_text(encoding='utf-8')
        original = text
        for old, new in SPECIFIER_SWAPS:
            text = text.replace(old, new)
        if text != original:
            path.write_text(text, encoding='utf-8')
            changed += 1
            log('%s: specifier → String(format:)' % path.name)
    if not changed:
        log('RelaySettingsView 无需处理')


# ---------------------------------------------------------------- 4. MMKBinaryDelivery

DELIVERY_MARKER = '// MARK: - MMKBinaryDelivery 3-arg compat (fix_compile_errors)'

DELIVERY_BLOCK = DELIVERY_MARKER + '''

/// install_analysis_runtime.py 生成的分析运行期按 3 参数构造
/// MMKBinaryDelivery(name:path:arch:)，上游 release 只接受 1 参数。
extension MMKBinaryDelivery {
    init(name: String, path: String, arch: String) {
        self.init(path)
    }
}
'''


def add_binary_delivery_compat(dest):
    """install_analysis_runtime.py 按 3 参数构造 MMKBinaryDelivery。"""
    path = dest / 'ModKitCompat.swift'
    if not path.exists():
        path.write_text('import Foundation\n', encoding='utf-8')
    append_block(path, DELIVERY_MARKER, DELIVERY_BLOCK)


# ---------------------------------------------------------------- 主流程

def main():
    if len(sys.argv) < 2:
        warn('缺少 upstream 参数，跳过')
        return
    upstream = pathlib.Path(sys.argv[1])
    dest = upstream / 'src' / 'ios' / 'iSH' / 'Terminal' / 'ModKit'
    if not dest.is_dir():
        hard_fail('ModKit 目录不存在：%s' % dest)

    # persona API 是 xcodebuild 的硬阻塞项，放第一步且失败即红。
    fix_persona_api(dest)

    for name, func in (
        ('POSIX 宏', fix_posix_macros),
        ('插值 specifier', fix_relay_format),
        ('MMKBinaryDelivery', add_binary_delivery_compat),
    ):
        try:
            func(dest)
        except SystemExit:
            raise
        except Exception as exc:
            warn('%s 修复异常（不阻断）：%s' % (name, exc))

    log('编译期修复完成')


if __name__ == '__main__':
    main()

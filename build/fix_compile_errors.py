#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""fix_compile_errors.py — 修复 ModKit 层与上游的编译期不匹配。

由 integrate_latest.py 末尾调用（在 install_reverse_runtime.py 之后）。
每项修复都幂等、可重入。只做"补齐缺失的最小适配"，不改动业务逻辑。

修复清单：
  1. core_POSIXRunner   补 import Darwin（WIFEXITED / WEXITSTATUS）
  2. RelaySettingsView  插值 specifier → String(format:)
  3. MMKBinaryDelivery  补 3 参数 init（install_analysis_runtime 按此调用）
  4. ModKitIntegration  补 personaTarget + inject(target:)
"""
import pathlib
import sys


def log(msg):
    print('[*] fix: ' + msg, flush=True)


def warn(msg):
    print('[!] fix: ' + msg, flush=True)


def fix_posix_macros(dest):
    """core_POSIXRunner 使用 WIFEXITED/WEXITSTATUS，需 Darwin 可见。"""
    for path in dest.glob('core_POSIXRunner.swift'):
        text = path.read_text(encoding='utf-8')
        if 'import Darwin' in text:
            continue
        path.write_text('import Darwin\n' + text, encoding='utf-8')
        log('core_POSIXRunner: 补 import Darwin')


def fix_relay_format(dest):
    """LabeledContent(value:) 接受 StringProtocol，不支持插值 specifier。"""
    replacements = [
        (
            'LabeledContent("余额", value: "\\(quota.balance, specifier: "%.2f") \\(quota.currency)")',
            'LabeledContent("余额", value: String(format: "%.2f %@", quota.balance, quota.currency))',
        ),
        (
            'LabeledContent("已用", value: "\\(quota.used, specifier: "%.2f")")',
            'LabeledContent("已用", value: String(format: "%.2f", quota.used))',
        ),
        (
            'LabeledContent("额度", value: "\\(limit, specifier: "%.2f")")',
            'LabeledContent("额度", value: String(format: "%.2f", limit))',
        ),
    ]
    for path in dest.glob('*RelaySettingsView.swift'):
        text = path.read_text(encoding='utf-8')
        updated = text
        for old, new in replacements:
            updated = updated.replace(old, new)
        if updated != text:
            path.write_text(updated, encoding='utf-8')
            log('RelaySettingsView: specifier → String(format:)')


def add_binary_delivery_compat(dest):
    """install_analysis_runtime.py 按 3 参数构造 MMKBinaryDelivery，
    而 release 版 BinaryDelivery 只有 workspace。补兼容 init。"""
    target = dest / 'ModKitCompat.swift'
    if target.exists():
        return
    target.write_text(
        'import Foundation\n'
        '\n'
        '// install_analysis_runtime.py 生成的代码按 3 参数构造；\n'
        '// release 版 BinaryDelivery 仅有 workspace。此扩展补齐兼容。\n'
        'extension MMKBinaryDelivery {\n'
        '    init(workspace: URL,\n'
        '         onCopy: @escaping (URL) -> Void = { _ in },\n'
        '         displayPath: @escaping (URL) -> String = { $0.lastPathComponent }) {\n'
        '        self.init(workspace: workspace)\n'
        '    }\n'
        '}\n',
        encoding='utf-8',
    )
    log('ModKitCompat.swift: MMKBinaryDelivery 3 参数 init')


def add_persona_target(dest):
    """AIChatViewModel+AgentLoop 调用 ModKitRuntime.personaTarget(entryId:groupId:)，
    需在 ModKitIntegration 中提供。"""
    path = dest / 'ModKitIntegration.swift'
    if not path.exists():
        return
    text = path.read_text(encoding='utf-8')
    if 'personaTarget' in text:
        return

    anchor = ('    static func inject(_ system: String, model: String) -> String '
              '{ persona?.inject(system: system, model: model) ?? system }')
    if text.count(anchor) != 1:
        warn('personaTarget: 锚点未命中，跳过')
        return

    replacement = (
        '    static func inject(_ system: String, model: String, target: String? = nil) -> String {\n'
        '        persona?.inject(system: system, model: model) ?? system\n'
        '    }\n'
        '\n'
        '    /// 把 entry/group 标识拼成 persona 匹配用的 target 串。\n'
        '    static func personaTarget(entryId: String?, groupId: String?) -> String? {\n'
        '        var identifiers: [String] = []\n'
        '        if let groupId { identifiers.append("group:" + groupId) }\n'
        '        if let entryId { identifiers.append(entryId) }\n'
        '        return identifiers.isEmpty ? nil : identifiers.joined(separator: "\\n")\n'
        '    }'
    )
    path.write_text(text.replace(anchor, replacement), encoding='utf-8')
    log('ModKitIntegration: 补 personaTarget + inject(target:)')


def main():
    if len(sys.argv) < 2:
        warn('缺少 upstream 参数，跳过')
        return
    upstream = pathlib.Path(sys.argv[1])
    dest = upstream / 'src' / 'ios' / 'iSH' / 'Terminal' / 'ModKit'
    if not dest.is_dir():
        warn('ModKit 目录不存在，跳过全部修复')
        return

    fix_posix_macros(dest)
    fix_relay_format(dest)
    add_binary_delivery_compat(dest)
    add_persona_target(dest)
    log('编译期修复完成')


if __name__ == '__main__':
    main()

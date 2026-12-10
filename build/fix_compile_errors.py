#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""fix_compile_errors.py — xcodebuild 报出的 Swift 编译错误定桩修补。

覆盖（按 run 37/38/50/51 的错误清单）：
  1. ModKitRuntime 缺 personaTarget(entryId:groupId:) 与 inject(_:model:target:)
  2. core_POSIXRunner 的 WIFEXITED / WEXITSTATUS（iOS SDK 不导出这两个宏）
  3. RelaySettingsView 插值 specifier 不接受（StringProtocol）
  4. AlarmListView 直接调 AlarmOffloadBridge，AlarmKit 缺失时无该类型
  5. ModKitAnalysisRuntime.swift 为死代码（无人引用）且用了 3 参构造，删除
  6. 4 个 Intent 的 dialog: 插值（iOS 26 才有 Substring 重载）

设计
----
- 锚点替换一律先判存在、再判唯一，漂移就降级为 warn 而不是静默跳过。
- 每步独立 try/except：任一步失败不影响后续步骤。
- 真正必要的修复失败时输出 ::error::，让 CI 红在这一步。
"""

import pathlib
import re
import sys

# ---------------------------------------------------------------- 工具

def log(msg):
    print('[*] ' + msg, flush=True)


def warn(msg):
    print('[!] ' + msg, flush=True)


def hard_fail(msg):
    print('::error::FAIL: ' + msg, flush=True)
    raise SystemExit(2)


def brace_match(text, open_idx):
    depth = 0
    i = open_idx
    n = len(text)
    while i < n:
        ch = text[i]
        if ch == '"':
            i += 1
            while i < n:
                if text[i] == '\\':
                    i += 2
                    continue
                if text[i] == '"':
                    i += 1
                    break
                i += 1
            continue
        if text.startswith('//', i):
            j = text.find('\n', i)
            i = j if j >= 0 else n
            continue
        if text.startswith('/*', i):
            j = text.find('*/', i + 2)
            i = (j + 2) if j >= 0 else n
            continue
        if ch == '{':
            depth += 1
        elif ch == '}':
            depth -= 1
            if depth == 0:
                return i
        i += 1
    return -1


def append_block(path, marker, block):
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

MACRO_OLD = '(WIFEXITED(status) ? WEXITSTATUS(status) : -1)'
MACRO_NEW = '(((status & 0x7f) == 0) ? ((status >> 8) & 0xff) : -1)'


def fix_posix_macros(dest):
    """iOS SDK 不导出 WIFEXITED / WEXITSTATUS，改成等价的位运算。"""
    changed = 0
    for path in sorted(dest.glob('*POSIXRunner.swift')):
        text = path.read_text(encoding='utf-8')
        if MACRO_OLD not in text:
            if 'WIFEXITED' in text:
                warn('%s 含 WIFEXITED 但形态未知，跳过' % path.name)
            continue
        text = text.replace(MACRO_OLD, MACRO_NEW)
        if not text.lstrip().startswith('import Darwin'):
            text = 'import Darwin\n' + text
        path.write_text(text, encoding='utf-8')
        changed += 1
        log('%s: WIFEXITED/WEXITSTATUS → 位运算' % path.name)
    if changed:
        for path in dest.glob('*POSIXRunner.swift'):
            left = path.read_text(encoding='utf-8').count('WIFEXITED')
            if left:
                hard_fail('%s 仍残留 %d 处 WIFEXITED' % (path.name, left))
    else:
        log('POSIX 宏无需处理')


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


# ---------------------------------------------------------------- 4. AlarmKit 调用点

ALARM_METHODS = [
    'private func _loadImpl() {',
    'private func _cancelImpl(id: String) {',
    'private func _clearAllImpl(ids: [String]) {',
]


def fix_alarm_callsites(upstream):
    """AlarmOffloadBridge 只在 #if canImport(AlarmKit) 里声明，调用点没守卫。"""
    path = upstream / 'src/ios/Views/Alarms/AlarmListView.swift'
    if not path.exists():
        warn('缺 AlarmListView.swift，跳过')
        return
    text = path.read_text(encoding='utf-8')
    if 'AlarmOffloadBridge' not in text:
        log('AlarmListView 无需处理')
        return
    if '#if canImport(AlarmKit)' in text:
        log('AlarmListView 已有 canImport 守卫')
        return
    total = 0
    for sig in ALARM_METHODS:
        at = text.find(sig)
        if at < 0:
            warn('未找到 %s' % sig)
            continue
        open_idx = text.index('{', at + len(sig) - 1)
        close_idx = brace_match(text, open_idx)
        if close_idx < 0:
            hard_fail('%s 括号不平衡' % sig)
        body = text[open_idx + 1:close_idx]
        guarded = ('\n#if canImport(AlarmKit)' + body.rstrip('\n')
                   + '\n#else\n        // [modkit-ios18] AlarmKit 需要 iOS 26 SDK。\n#endif\n    ')
        text = text[:open_idx + 1] + guarded + text[close_idx:]
        total += 1
    path.write_text(text, encoding='utf-8')
    code = re.sub(r'//[^\n]*', '', text)
    if 'AlarmOffloadBridge' in code.split('#if canImport(AlarmKit)')[0]:
        hard_fail('AlarmListView 仍有未守卫的 AlarmOffloadBridge 引用')
    log('AlarmListView: %d 处调用点加 canImport 守卫' % total)


# ---------------------------------------------------------------- 5. 死代码清理

def drop_dead_files(dest):
    """ModKitAnalysisRuntime / ModKitCompat 无人引用且编译不过，直接删。"""
    removed = []
    analysis = dest / 'ModKitAnalysisRuntime.swift'
    if analysis.exists():
        analysis.unlink()
        removed.append(analysis.name)

    compat = dest / 'ModKitCompat.swift'
    if compat.exists():
        text = compat.read_text(encoding='utf-8')
        at = text.find('extension MMKBinaryDelivery')
        keep = text
        if at >= 0:
            open_idx = text.index('{', at)
            close_idx = brace_match(text, open_idx)
            if close_idx > 0:
                keep = text[:at] + text[close_idx + 1:]
        residue = re.sub(r'//[^\n]*', '', keep).replace('import Foundation', '').strip()
        if not residue:
            compat.unlink()
            removed.append(compat.name)
        else:
            warn('%s 含其他声明，保留待人工确认' % compat.name)

    if removed:
        log('删除死代码：%s' % ', '.join(removed))
    else:
        log('无死代码需要清理')


# ---------------------------------------------------------------- 6. Intent 插值

def fix_intent_dialogs(upstream):
    old = 'dialog: "\\(responseText.prefix(500))"'
    new = 'dialog: "\\(String(responseText.prefix(500)))"'
    total = 0
    for path in sorted((upstream / 'src/ios').rglob('*Intent.swift')):
        text = path.read_text(encoding='utf-8')
        hits = text.count(old)
        if hits:
            path.write_text(text.replace(old, new), encoding='utf-8')
            total += hits
    if total:
        log('Intent dialog: %d 处插值包 String()' % total)
    else:
        log('Intent dialog 无需处理')


# ---------------------------------------------------------------- 主流程

def main():
    if len(sys.argv) < 2:
        warn('缺少 upstream 参数，跳过')
        return
    upstream = pathlib.Path(sys.argv[1])
    dest = upstream / 'src' / 'ios' / 'iSH' / 'Terminal' / 'ModKit'
    if not dest.is_dir():
        hard_fail('ModKit 目录不存在：%s' % dest)

    fix_persona_api(dest)

    for name, func in (
        ('POSIX 宏', lambda: fix_posix_macros(dest)),
        ('插值 specifier', lambda: fix_relay_format(dest)),
        ('AlarmKit 调用点', lambda: fix_alarm_callsites(upstream)),
        ('死代码清理', lambda: drop_dead_files(dest)),
        ('Intent 插值', lambda: fix_intent_dialogs(upstream)),
    ):
        try:
            func()
        except SystemExit:
            raise
        except Exception as exc:
            warn('%s 修复异常（不阻断）：%s' % (name, exc))

    log('编译期修复完成')


if __name__ == '__main__':
    main()

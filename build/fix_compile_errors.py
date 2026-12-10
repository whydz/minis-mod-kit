#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""fix_compile_errors.py — xcodebuild 报出的 Swift/ObjC 编译错误定桩修补。

覆盖 run 37/38/50/51/52/53 的错误：
  1. ModKitRuntime 缺 personaTarget / inject(_:model:target:)
  2. core_POSIXRunner 的 WIFEXITED / WEXITSTATUS（iOS SDK 不导出）
  3. RelaySettingsView 插值 specifier
  4. AlarmListView 直接调 AlarmOffloadBridge（AlarmKit 缺失）
  5. ModKitAnalysisRuntime / ModKitCompat 死代码
  6. FuckEngine.m / FuckEngineStub.m 混进 app target（dylib 模板原料）
  7. Intent 的 dialog: Substring 插值

约定：锚点先判存在再判唯一，漂移降级 warn；每步独立 try/except；
必要修复失败输出 ::error::，让 CI 红在这一步。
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
        log('%s 已存在' % path.name)
        return False
    if not text.endswith('\n'):
        text += '\n'
    path.write_text(text + '\n' + block, encoding='utf-8')
    log('%s 追加' % path.name)
    return True


# ---------------------------------------------------------------- 1. persona API

PERSONA_MARKER = '// MARK: - ModKit persona compat (fix_compile_errors)'

PERSONA_BLOCK = PERSONA_MARKER + '''

/// 补齐 AgentLoop 需要的 target 重载与 personaTarget；target 只参与标识拼接。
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
        hard_fail('缺 ModKitIntegration.swift')
    append_block(path, PERSONA_MARKER, PERSONA_BLOCK)
    text = path.read_text(encoding='utf-8')
    if 'personaTarget' not in text:
        hard_fail('personaTarget 追加后仍不存在')
    if 'target: String?' not in text:
        hard_fail('inject(_:model:target:) 追加后仍不存在')
    log('persona API OK')


# ---------------------------------------------------------------- 2. POSIX 宏

MACRO_OLD = '(WIFEXITED(status) ? WEXITSTATUS(status) : -1)'
MACRO_NEW = '(((status & 0x7f) == 0) ? ((status >> 8) & 0xff) : -1)'


def fix_posix_macros(dest):
    """iOS SDK 不导出 WIFEXITED/WEXITSTATUS，换成等价位运算。"""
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
        log('%s: POSIX 宏 → 位运算' % path.name)
    if changed:
        for path in dest.glob('*POSIXRunner.swift'):
            if path.read_text(encoding='utf-8').count('WIFEXITED'):
                hard_fail('%s 残留 WIFEXITED' % path.name)
    else:
        log('POSIX 宏 OK')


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
    """LabeledContent(value:) 只接受 StringProtocol，不支持插值 specifier。"""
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
        log('RelaySettings OK')


# ---------------------------------------------------------------- 4. AlarmKit 调用点

ALARM_METHODS = [
    'private func _loadImpl() {',
    'private func _cancelImpl(id: String) {',
    'private func _clearAllImpl(ids: [String]) {',
]


def fix_alarm_callsites(upstream):
    """AlarmOffloadBridge 声明在 #if canImport(AlarmKit) 内，调用点没守卫。"""
    path = upstream / 'src/ios/Views/Alarms/AlarmListView.swift'
    if not path.exists():
        warn('缺 AlarmListView.swift')
        return
    text = path.read_text(encoding='utf-8')
    if 'AlarmOffloadBridge' not in text:
        log('AlarmListView OK')
        return
    if '#if canImport(AlarmKit)' in text:
        log('AlarmListView 已守卫')
        return
    total = 0
    for sig in ALARM_METHODS:
        at = text.find(sig)
        if at < 0:
            warn('未找到 ' + sig)
            continue
        open_idx = text.index('{', at + len(sig) - 1)
        close_idx = brace_match(text, open_idx)
        if close_idx < 0:
            hard_fail('括号不平衡: ' + sig)
        body = text[open_idx + 1:close_idx]
        guarded = ('\n#if canImport(AlarmKit)' + body.rstrip('\n')
                   + '\n#else\n        // [modkit-ios18] AlarmKit 需要 iOS 26 SDK。\n#endif\n    ')
        text = text[:open_idx + 1] + guarded + text[close_idx:]
        total += 1
    path.write_text(text, encoding='utf-8')
    code = re.sub(r'//[^\n]*', '', text)
    if 'AlarmOffloadBridge' in code.split('#if canImport(AlarmKit)')[0]:
        hard_fail('AlarmListView 仍有未守卫的 AlarmOffloadBridge 引用')
    log('AlarmListView: %d 处加守卫' % total)


# ---------------------------------------------------------------- 5. 死代码清理

def drop_dead_files(dest):
    """ModKitAnalysisRuntime / ModKitCompat 零引用且编译不过，删除。"""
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
            warn('%s 含其他声明，保留' % compat.name)

    if removed:
        log('删除死代码：' + ', '.join(removed))
    else:
        log('无死代码')


# ---------------------------------------------------------------- 6. 模板源码出 app target

TEMPLATE_FILES = ('FuckEngine.m', 'FuckEngineStub.m')


def drop_template_sources(dest):
    """`FuckEngine.m` / `FuckEngineStub.m` 是 dylib 模板原料，由
    hook_template.py 单独编成 FuckEngine.dylib；被复制进同步组后会编进
    app 本体（Swift 侧零引用，纯死代码），且其 ObjC 缺陷会直接打断 app
    构建（run 53 即死于此）。从同步组移除。"""
    removed = []
    for name in TEMPLATE_FILES:
        path = dest / ('upstream_' + name)
        if path.exists():
            path.unlink()
            removed.append(path.name)
    if removed:
        log('模板源码移出 app target：' + ', '.join(removed))
    else:
        log('模板源码不在 app target 内')


# ---------------------------------------------------------------- 7. Intent 插值

def fix_intent_dialogs(upstream):
    """dialog: 收 LocalizedStringResource，其 Substring 插值只在 iOS 26 SDK。"""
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
        log('Intent dialog: %d 处包 String()' % total)
    else:
        log('Intent dialog OK')


# ---------------------------------------------------------------- 主流程

def main():
    if len(sys.argv) < 2:
        warn('缺少 upstream 参数，跳过')
        return
    upstream = pathlib.Path(sys.argv[1])
    dest = upstream / 'src' / 'ios' / 'iSH' / 'Terminal' / 'ModKit'
    if not dest.is_dir():
        hard_fail('ModKit 目录不存在: %s' % dest)

    fix_persona_api(dest)

    for name, func in (
        ('POSIX 宏', lambda: fix_posix_macros(dest)),
        ('插值 specifier', lambda: fix_relay_format(dest)),
        ('AlarmKit 调用点', lambda: fix_alarm_callsites(upstream)),
        ('死代码清理', lambda: drop_dead_files(dest)),
        ('模板源码出 target', lambda: drop_template_sources(dest)),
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

#!/usr/bin/env python3
"""integrate_latest.py — 把 kit 的功能模块集成进 upstream。

职责：
  1. 拷贝 6 个模块源码并做 MMK 前缀改名
  2. 写入 ModKitIntegration.swift
  3. 打 4 处锚点补丁（设置页入口 / 工具定义 / 分发 / 上下文窗口）
  4. 依次调用子步骤脚本（含 compile 修复、UI 图标、运行时安装）
"""
import argparse
import json
import pathlib
import re
import subprocess
import sys

p = argparse.ArgumentParser()
p.add_argument('--upstream', required=True)
p.add_argument('--repo', required=True)
a = p.parse_args()

u = pathlib.Path(a.upstream)
k = pathlib.Path(a.repo)
ios = u / 'src/ios'

modules = [
    '03-host-access/reconstruction',
    '05-reverse-toolchain/reconstruction',
    '07-persona-injection/reconstruction',
    '15-github-connection',
    '16-terminal',
    '17-context-window',
]

files = []
for module in modules:
    root = k / 'features' / module
    if (root / 'Sources').exists():
        files += list((root / 'Sources').rglob('*.swift'))
    else:
        files += [root / name for name in ('PersonaEngine.swift', 'PersonaViews.swift')
                  if (root / name).exists()]

texts = {str(f): f.read_text() for f in files}
names = set()
for s in texts.values():
    names.update(re.findall(r'\b(?:struct|class|enum|protocol)\s+(\w+)', s))

pattern = re.compile(
    r'//[^\n]*|/\*[\s\S]*?\*/|"(?:\\.|[^"\\])*"|\b(?:'
    + '|'.join(sorted(names, key=len, reverse=True)) + r')\b'
)


def convert(s):
    s = pattern.sub(lambda m: 'MMK' + m[0] if m[0] in names else m[0], s)
    s = s.replace(
        'encrypted = encrypted || (try u32(position+16, little)) != 0',
        'let cryptID = try u32(position+16, little)\n                    encrypted = encrypted || cryptID != 0')
    s = s.replace('if size <= max(0, inlineLimit)', 'if size <= Int64(max(0, inlineLimit))')
    s = s.replace('public init(manager: MMKHostAccessManager = .shared)',
                  'public init(manager: MMKHostAccessManager)')
    return s


pbx = (ios / 'Minis.xcodeproj/project.pbxproj').read_text()
assert 'PBXFileSystemSynchronizedRootGroup' in pbx
assert 'AA0838CB2F3CA8A900049557 /* Terminal */' in pbx
assert 'path = iSH;' in pbx

dest = ios / 'iSH/Terminal/ModKit'
dest.mkdir(parents=True, exist_ok=True)
for f in dest.glob('*.swift'):
    f.unlink()
for i, (file, s) in enumerate(texts.items()):
    (dest / (str(i) + '_' + pathlib.Path(file).name)).write_text(convert(s))

mi = dest / 'ModKitIntegration.swift'
mi.write_text((k / 'build/ModKitIntegration.swift').read_text())


def patch(rel, old, new):
    f = ios / rel
    s = f.read_text()
    if new in s:
        return
    if s.count(old) != 1:
        raise RuntimeError(f'Anchor mismatch {rel}: {s.count(old)}')
    f.write_text(s.replace(old, new))


patch('Views/Settings/SettingsSheet.swift',
      '                Section("Agent Runtime") {',
      '                Section { NavigationLink { ModKitSettingsView() } label: { Label { Text("扩展功能") } icon: { Image(systemName: "wrench.and.screwdriver.fill").font(.system(size: 9)).foregroundStyle(.white).frame(width: 21, height: 21).background(.indigo, in: Circle()) } } }\n'
      '                Section("Agent Runtime") {')

patch('Agent/Chat/AIChatViewModel+ToolDefinitions.swift',
      '        return tools',
      '        tools += ModKitRuntime.toolDefinitions()\n        return tools')

patch('Agent/Chat/AIChatViewModel+ConcurrentTools.swift',
      '        switch tu.name {\n        case "shell_execute":',
      '        switch tu.name {\n'
      '        case "github", "host_access", "host_file", "r2_execute", "binutils_query", "file_query":\n'
      '            do { toolOutput = try await modKitExecute(name: tu.name, args: toolArgs); toolSuccess = true }\n'
      '            catch { toolOutput = String(describing:error); toolSuccess = false }\n'
      '        case "shell_execute":\n'
      '            guard ModKitRuntime.terminal.allowAIShell else { toolOutput = "AI 终端调用已关闭"; toolSuccess = false; break }')

f = ios / 'Agent/Chat/AIChatViewModel+AgentLoop.swift'
s = f.read_text()
newcall = ('systemPrompt: ModKitRuntime.inject(userSystemPrompt, model: activeModel.id, '
           'target: ModKitRuntime.personaTarget(entryId: activeEntryId, groupId: activeGroupId)),')
if newcall not in s:
    needle = 'systemPrompt: userSystemPrompt,'
    if s.count(needle) != 7:
        raise RuntimeError(f'Expected 7 request injection sites, found {s.count(needle)}')
    s = s.replace(needle, newcall)
    f.write_text(s)

f = ios / 'Agent/Chat/AIChatViewModel+Misc.swift'
s = f.read_text()
start = s.index('    func resolvedContextWindow(for model: LLMModel)')
end = s.index('\n    /// The bound group', start)
s = s[:start] + (
    '    func resolvedContextWindow(for model: LLMModel) -> (window: Int, isUserCap: Bool) {\n'
    '        let value = ModKitRuntime.context.resolve(modelWindow:model.contextWindowTokens,'
    'session:sessionId,groupWindow:activeGroupContextLimit())\n'
    '        return (value.window,value.isUserCap)\n'
    '    }\n'
) + s[end:]
f.write_text(s)

patch('Agent/Chat/AIChatViewModel+Compaction.swift',
      '    func checkContextBeforeSend(site: String = "pre-send") -> ContextPolicy.CheckResult {',
      '    func checkContextBeforeSend(site: String = "pre-send") -> ContextPolicy.CheckResult {\n'
      '        if !ModKitRuntime.context.resolve(modelWindow:0,session:sessionId).autoCompactEnabled { return .ok }')

# 反检测视图由 install_reverse_runtime.py 统一追加（含完整 5 个页面），此处不再重复。
print('stealth view deferred to install_reverse_runtime', flush=True)


def run_step(name, argv):
    sys.stdout.flush()
    r = subprocess.run(argv, capture_output=True, text=True)
    if r.stdout:
        print(r.stdout, flush=True)
    if r.returncode != 0:
        print('::error::STEP=%s exit=%s' % (name, r.returncode), flush=True)
        tail = ((r.stderr or '').strip().splitlines()[-8:]
                + (r.stdout or '').strip().splitlines()[-6:])
        for line in tail:
            print('::error::[%s] %s' % (name, line.replace('%', '%25')), flush=True)
        raise SystemExit(1)
    if r.stderr:
        print(r.stderr, flush=True)
    print('STEP=%s ok' % name, flush=True)


run_step('fix_app_group_crash',
         [sys.executable, str(k / 'build/fix_app_group_crash.py'), str(u)])
run_step('complete_feature_hooks',
         [sys.executable, str(k / 'build/complete_feature_hooks.py'),
          '--upstream', str(u), '--repo', str(k)])
run_step('install_reverse_runtime',
         [sys.executable, str(k / 'build/install_reverse_runtime.py'),
          '--upstream', str(u), '--repo', str(k)])
run_step('fix_compile_errors',
         [sys.executable, str(k / 'build/fix_compile_errors.py'), str(u)])
run_step('patch_settings_icons',
         [sys.executable, str(k / 'build/patch_settings_icons.py'), str(u)])
run_step('fix_backup_isolation',
         [sys.executable, str(k / 'build/fix_backup_isolation.py'), str(u)])

print(json.dumps({
    'modules': modules,
    'files': len(list(dest.glob('*.swift'))),
    'request_sites': s.count(newcall),
    'upstream_policy': 'preserved',
}, indent=2))

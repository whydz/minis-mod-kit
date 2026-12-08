#!/usr/bin/env python3
import argparse,pathlib,re,json,subprocess,sys
p=argparse.ArgumentParser();p.add_argument('--upstream',required=True);p.add_argument('--repo',required=True);a=p.parse_args()
u=pathlib.Path(a.upstream);k=pathlib.Path(a.repo);ios=u/'src/ios'
modules=['03-host-access/reconstruction','05-reverse-toolchain/reconstruction','07-persona-injection/reconstruction','15-github-connection','16-terminal','17-context-window']
files=[]
for module in modules:
 root=k/'features'/module
 files += list((root/'Sources').rglob('*.swift')) if (root/'Sources').exists() else [root/name for name in ('PersonaEngine.swift','PersonaViews.swift') if (root/name).exists()]
texts={str(f):f.read_text() for f in files};names=set()
for s in texts.values():names.update(re.findall(r'\b(?:struct|class|enum|protocol)\s+(\w+)',s))
pattern=re.compile(r'//[^\n]*|/\*[\s\S]*?\*/|"(?:\\.|[^"\\])*"|\b(?:'+ '|'.join(sorted(names,key=len,reverse=True))+r')\b')
def convert(s):
 s=pattern.sub(lambda m:'MMK'+m[0] if m[0] in names else m[0],s)
 s=s.replace('encrypted = encrypted || (try u32(position+16, little)) != 0','let cryptID = try u32(position+16, little)\n                    encrypted = encrypted || cryptID != 0')
 s=s.replace('if size <= max(0, inlineLimit)', 'if size <= Int64(max(0, inlineLimit))')
 s=s.replace('public init(manager: MMKHostAccessManager = .shared)', 'public init(manager: MMKHostAccessManager)')
 return s
pbx=(ios/'Minis.xcodeproj/project.pbxproj').read_text()
assert 'PBXFileSystemSynchronizedRootGroup' in pbx and 'AA0838CB2F3CA8A900049557 /* Terminal */' in pbx and 'path = iSH;' in pbx
dest=ios/'iSH/Terminal/ModKit';dest.mkdir(parents=True,exist_ok=True)
for f in dest.glob('*.swift'):f.unlink()
for i,(file,s) in enumerate(texts.items()):(dest/(str(i)+'_'+pathlib.Path(file).name)).write_text(convert(s))
mi=dest/'ModKitIntegration.swift'
mi.write_text((k/'build/ModKitIntegration.swift').read_text())
def patch(rel,old,new):
 f=ios/rel;s=f.read_text()
 if new in s:return
 if s.count(old)!=1:raise RuntimeError(f'Anchor mismatch {rel}: {s.count(old)}')
 f.write_text(s.replace(old,new))
patch('Views/Settings/SettingsSheet.swift','                Section("Agent Runtime") {','                Section { NavigationLink { ModKitSettingsView() } label: { Label("扩展功能", systemImage: "wrench.and.screwdriver") } }\n                Section("Agent Runtime") {')
patch('Agent/Chat/AIChatViewModel+ToolDefinitions.swift','        return tools','        tools += ModKitRuntime.toolDefinitions()\n        return tools')
old='        switch tu.name {\n        case "shell_execute":'
new='''        switch tu.name {
        case "github", "host_access", "host_file", "r2_execute", "binutils_query", "file_query":
            do { toolOutput = try await modKitExecute(name: tu.name, args: toolArgs); toolSuccess = true }
            catch { toolOutput = String(describing:error); toolSuccess = false }
        case "shell_execute":
            guard ModKitRuntime.terminal.allowAIShell else { toolOutput = "AI 终端调用已关闭"; toolSuccess = false; break }'''
patch('Agent/Chat/AIChatViewModel+ConcurrentTools.swift',old,new)
f=ios/'Agent/Chat/AIChatViewModel+AgentLoop.swift';s=f.read_text()
newcall='systemPrompt: ModKitRuntime.inject(userSystemPrompt, model: activeModel.id, target: ModKitRuntime.personaTarget(entryId: activeEntryId, groupId: activeGroupId)),'
if newcall not in s:
 needle='systemPrompt: userSystemPrompt,'
 if s.count(needle)!=7:raise RuntimeError(f'Expected 7 request injection sites, found {s.count(needle)}')
 s=s.replace(needle,newcall);f.write_text(s)
f=ios/'Agent/Chat/AIChatViewModel+Misc.swift';s=f.read_text();start=s.index('    func resolvedContextWindow(for model: LLMModel)');end=s.index('\n    /// The bound group',start)
s=s[:start]+'''    func resolvedContextWindow(for model: LLMModel) -> (window: Int, isUserCap: Bool) {
        let value = ModKitRuntime.context.resolve(modelWindow:model.contextWindowTokens,session:sessionId,groupWindow:activeGroupContextLimit())
        return (value.window,value.isUserCap)
    }
'''+s[end:];f.write_text(s)
patch('Agent/Chat/AIChatViewModel+Compaction.swift','    func checkContextBeforeSend(site: String = "pre-send") -> ContextPolicy.CheckResult {','    func checkContextBeforeSend(site: String = "pre-send") -> ContextPolicy.CheckResult {\n        if !ModKitRuntime.context.resolve(modelWindow:0,session:sessionId).autoCompactEnabled { return .ok }')

# 07 UI：改成显示当前启用的清单名（文件名不带模块号，用通配取）
pv=sorted(dest.glob('*PersonaViews.swift'))
if not pv:
 print('WARN: PersonaViews copy not found, skip label patch', flush=True)
else:
 f=pv[0];t=f.read_text()
 old_armed='    private var armed: Bool { store.enabled && store.personas.contains { $0.enabled && !$0.content.isEmpty } }'
 new_armed='''    private var activePersona: MMKPersona? {
        guard store.enabled else { return nil }
        return store.personas.first { $0.enabled && !$0.content.isEmpty }
    }
    private var armed: Bool { activePersona != nil }'''
 if 'activePersona' not in t and t.count(old_armed)==1:
  t=t.replace(old_armed,new_armed)
  t=t.replace('"已启用 · 范围待匹配"','"已启用：\\(activePersona?.name ?? "未命名")"')
  f.write_text(t)
  print('persona label patched ->', f.name, flush=True)
 else:
  print('WARN: persona label anchor mismatch, skip', flush=True)

# 08 反检测脚本：设置入口（名称对齐 GitHub features/08-stealth-js）
t=mi.read_text()
if 'ModKitStealthSettingsView' not in t:
 anchor='            NavigationLink("思维注入") { ModKitPersonaView() }'
 if t.count(anchor)==1:
  t=t.replace(anchor, anchor+'\n            NavigationLink("反检测脚本") { ModKitStealthSettingsView() }')
  t+='''

@MainActor struct ModKitStealthSettingsView: View {
    @AppStorage("reverse.stealth.enabled") private var enabled = true
    @AppStorage("reverse.stealth.seed") private var seed = 20260101
    var body: some View {
        Form {
            Toggle("启用反检测脚本", isOn: $enabled)
            Stepper(value: $seed, in: 1...99999999) { Text("指纹种子 \\(seed)") }
            Section {
                Text("注入到内置浏览器：canvas / WebGL / AudioContext / WebRTC / permissions / chrome 缺失。固定种子使同一站点噪点稳定，避免会话间指纹漂移。")
                    .font(.caption).foregroundStyle(.secondary)
            }
        }.navigationTitle("反检测脚本")
    }
}
'''
  mi.write_text(t)
  print('stealth settings wired', flush=True)
 else:
  print('WARN: stealth settings anchor mismatch', flush=True)


def run_step(name, argv):
    sys.stdout.flush()
    r=subprocess.run(argv, capture_output=True, text=True)
    if r.stdout: print(r.stdout, flush=True)
    if r.returncode!=0:
        print('::error::STEP=%s exit=%s' % (name, r.returncode), flush=True)
        for line in (r.stderr or '').splitlines()[-30:]:
            print('::error::[%s] %s' % (name, line.replace('%','%25')), flush=True)
        raise SystemExit(1)
    if r.stderr: print(r.stderr, flush=True)
    print('STEP=%s ok' % name, flush=True)


run_step('fix_app_group_crash', [sys.executable, str(k/'build/fix_app_group_crash.py'), str(u)])
run_step('complete_feature_hooks', [sys.executable, str(k/'build/complete_feature_hooks.py'), '--upstream', str(u), '--repo', str(k)])
run_step('install_reverse_runtime', [sys.executable, str(k/'build/install_reverse_runtime.py'), '--upstream', str(u), '--repo', str(k)])
print(json.dumps({'modules':modules,'files':len(list(dest.glob('*.swift'))),'request_sites':s.count(newcall),'upstream_policy':'preserved'},indent=2))

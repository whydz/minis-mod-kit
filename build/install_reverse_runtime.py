#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""install_reverse_runtime.py — 由 integrate_latest.py 末尾调用。
新增 5 项：01 动态注入器 / 04 Hook 编译器 / 13 自签工具包 / 09 中转站 / 08 反检测脚本。
01/04 用作者原封源码 + core；ObjC 依赖由 ModKitShim.swift 纯 Swift 等价实现满足。
视图内容在 SettingsViews.swift（避免大内容截断）。
"""
import argparse, pathlib, re, shutil, subprocess, zipfile

BINARIES = ['opainject','ldid','decrypt_helper.dylib','AVCodec.dylib',
    'ct_bypass','libcrypto.3.dylib','libiosexec.1.dylib','libxar.1.dylib',
    'insert_dylib','optool','install_name_tool','trollstorehelper']
VERBATIM_MODULES = [('08-stealth-js','src'),('09-relay-quota','src')]
UPSTREAM_VERBATIM = [
    ('01-dynamic-injector','src/DynamicInjector.swift'),
    ('04-hook-compiler','src/HookKit.swift'),
    ('04-hook-compiler','src/Engine/FuckEngine.m'),
    ('04-hook-compiler','src/Engine/FuckEngineStub.m'),
]
CORE_FILES = ['ToolError.swift','POSIXRunner.swift','JailbreakRoot.swift']
IMPORT_RULES = [
    ('Combine',[r'\bObservableObject\b',r'@Published\b',r'\bPassThroughSubject\b',r'\bCurrentValueSubject\b',r'\bAnyCancellable\b']),
    ('Security',[r'\bSecItem\w+',r'\bkSec\w+',r'\bSecCertificate\w*',r'\bSecTrust\w*',r'\bSecKey\w*',r'\bsec_protocol_\w+']),
    ('Network',[r'\bNWListener\b',r'\bNWConnection\b',r'\bNWParameters\b',r'\bNWProtocol\w+',r'\bNWEndpoint\b']),
    ('CryptoKit',[r'\bAES\.GCM\b',r'\bHMAC<',r'\bInsecure\.',r'\bSHA256\.hash\b']),
]

def log(m): print('[*] '+m, flush=True)
def warn(m): print('[!] '+m, flush=True)
def fail(m): print('::error::FAIL: '+m, flush=True); print('[x] '+m, flush=True); raise SystemExit(2)

def patch(path, old_anchors, new, label, marker=None, required=False):
    if isinstance(old_anchors, str): old_anchors = [old_anchors]
    if marker is None:
        tail = [l.strip() for l in new.strip().splitlines() if l.strip()]
        marker = tail[-1] if tail else new.strip()
    if not path.exists():
        if required: fail('缺文件 %s' % path)
        warn('%s 跳过：%s 不存在' % (label, path.name)); return False
    text = path.read_text(encoding='utf-8')
    if marker in text: log('%s 已打过，跳过' % label); return False
    for a in old_anchors:
        if text.count(a) == 1:
            path.write_text(text.replace(a, new), encoding='utf-8'); log('%s ✓' % label); return True
    if required: fail('%s 无唯一锚点' % label)
    warn('%s 未命中锚点，跳过（不阻断）' % label); return False

def ensure_imports(path):
    src = path.read_text(encoding='utf-8')
    imports = set(re.findall(r'^import\s+(\w+)', src, re.M))
    body = re.sub(r'//[^\n]*','',src); body = re.sub(r'/\*[\s\S]*?\*/','',body); body = re.sub(r'"(?:\\.|[^"\\])*"','""',body)
    needed = [m for m,pats in IMPORT_RULES if m not in imports and any(re.search(p,body) for p in pats)]
    if needed: path.write_text(''.join('import %s\n'%m for m in needed)+src, encoding='utf-8')
    return needed

def copy_build_files(kit,dest):
    for name in ('ModKitReverseTools.swift','ModKitBundleLocator.swift','ModKitShim.swift'):
        src = kit/'build'/name
        if not src.exists(): fail('缺 %s' % src)
        (dest/name).write_text(src.read_text(encoding='utf-8'), encoding='utf-8'); log('拷入 %s' % name)

def copy_upstream_verbatim(kit,dest):
    n=0
    for module,rel in UPSTREAM_VERBATIM:
        src = kit/'features'/module/rel
        if not src.exists(): warn('缺 %s' % src); continue
        (dest/('upstream_'+src.name)).write_text(src.read_text(encoding='utf-8'), encoding='utf-8'); n+=1; log('原封 %s' % src.name)
    for name in CORE_FILES:
        src = kit/'core'/name
        if not src.exists(): warn('缺 core/%s' % name); continue
        (dest/('core_'+name)).write_text(src.read_text(encoding='utf-8'), encoding='utf-8'); n+=1; log('原封 core/%s' % name)
    log('01/04 原封 + core 共 %d 文件' % n)

def copy_verbatim(kit,dest):
    total=fixed=0
    for module,sub in VERBATIM_MODULES:
        root = kit/'features'/module/sub
        if not root.exists(): warn('缺目录 %s' % root); continue
        for i,swift in enumerate(sorted(root.rglob('*.swift'))):
            t = dest/('v%02d_%s_%s' % (i,module.split('-')[0],swift.name))
            t.write_text(swift.read_text(encoding='utf-8'), encoding='utf-8'); total+=1
            if ensure_imports(t): fixed+=1; log('补 import → %s' % t.name)
    log('08/09 共 %d 文件，%d 补 import' % (total,fixed))

TOOL_DEFS = (
    '        result.append(AgentToolDefinition(name:"hook_compile",'
    'description:"把 hook 配置写进模板 dylib 的 __DATA,__fuckeng_hk 并签名。hooks 是 JSON 数组，每项含 className/methodName/isClassMethod/hookType。",'
    'parameters:["tool_title":title,"hooks":string("JSON array"),"name":string("dylib name")],required:["tool_title","hooks"]))\n'
    '        result.append(AgentToolDefinition(name:"dylib_inject",'
    'description:"把 dylib 注入已运行的目标 App。mode 默认 clean。",'
    'parameters:["tool_title":title,"dylib_path":string("abs path"),"bundle_id":string("bundle id"),"mode":string("clean|standard")],'
    'required:["tool_title","dylib_path","bundle_id"]))\n'
)
DISPATCH = (
    '        if name == "hook_compile" {\n'
    '            let raw = (args["hooks"] as? String) ?? "[]"\n'
    '            let outName = (args["name"] as? String) ?? "HookPayload"\n'
    '            let hooks = try HookConfigParser.parse(raw)\n'
    '            let url = try HookConfigBuilder.build(hooks: hooks, name: outName)\n'
    '            return "产物：\\(url.path)，\\(hooks.count) 条 hook"\n'
    '        }\n'
    '        if name == "dylib_inject" {\n'
    '            let dylib = try need("dylib_path")\n'
    '            let bundleID = try need("bundle_id")\n'
    '            let rawMode = (args["mode"] as? String) ?? "clean"\n'
    '            let mode: DynamicInjectMode = (rawMode == "standard") ? .standard : .clean\n'
    '            return await withCheckedContinuation { (cont: CheckedContinuation<String, Never>) in\n'
    '                DynamicInjector.inject(dylibPath: dylib, bundleID: bundleID, mode: mode) { o in cont.resume(returning: o.message) }\n'
    '            }\n'
    '        }\n'
)
SETTINGS_ANCHOR = '            NavigationLink("思维注入") { ModKitPersonaView() }'
SETTINGS_NEW = (
    '            NavigationLink("思维注入") { ModKitPersonaView() }\n'
    '            NavigationLink("动态注入器") { ModKitInjectorView() }\n'
    '            NavigationLink("Hook 编译器") { ModKitHookView() }\n'
    '            NavigationLink("自签/注入工具包") { ModKitSideloadView() }\n'
    '            NavigationLink("中转站") { RelaySettingsView() }\n'
    '            NavigationLink("反检测脚本") { ModKitStealthSettingsView() }'
)

def patch_integration(dest):
    f = dest/'ModKitIntegration.swift'
    if not f.exists(): fail('缺 ModKitIntegration.swift')
    patch(f, '        return result\n    }\n}', TOOL_DEFS+'        return result\n    }\n}',
          label='[工具定义]', marker='name:"hook_compile"')
    patch(f, '        if name == "github" {', DISPATCH+'        if name == "github" {',
          label='[分发]', marker='if name == "hook_compile" {')
    patch(f, SETTINGS_ANCHOR, SETTINGS_NEW, label='[设置页] 5 入口', marker='NavigationLink("反检测脚本")')
    t = f.read_text(encoding='utf-8')
    if 'ModKitSideloadView' not in t:
        sv = (pathlib.Path(__file__).parent/'SettingsViews.swift').read_text(encoding='utf-8')
        if 'UIPasteboard' in sv and 'import UIKit' not in t:
            t = t.replace('import SwiftUI','import SwiftUI\nimport UIKit',1)
        f.write_text(t+sv, encoding='utf-8'); log('[设置页] 视图追加 ✓')

NEW_CASE = (
    '        case "hook_compile", "dylib_inject":\n'
    '            do { toolOutput = try await modKitExecute(name: tu.name, args: toolArgs); toolSuccess = true }\n'
    '            catch { toolOutput = String(describing:error); toolSuccess = false }\n'
)

def patch_dispatch_list(ios):
    f = ios/'Agent'/'Chat'/'AIChatViewModel+ConcurrentTools.swift'
    patch(f, '        case "shell_execute":', NEW_CASE+'        case "shell_execute":',
          label='[分发列表]', marker='case "hook_compile", "dylib_inject":')

PERSONA_OLD = ('    private var armed: Bool { store.enabled && '
    'store.personas.contains { $0.enabled && !$0.content.isEmpty } }')
PERSONA_NEW = (
    '    private var activePersona: MMKPersona? {\n'
    '        guard store.enabled else { return nil }\n'
    '        return store.personas.first { $0.enabled && !$0.content.isEmpty }\n'
    '    }\n'
    '    private var armed: Bool { activePersona != nil }'
)

def patch_persona(dest):
    files = sorted(dest.glob('*PersonaViews.swift'))
    if not files: warn('[07] 未找到 PersonaViews'); return False
    f = files[0]; t = f.read_text(encoding='utf-8')
    if 'activePersona' in t: log('[07] 已处理'); return False
    if PERSONA_OLD not in t: warn('[07] 未匹配 armed'); return False
    t2 = t.replace(PERSONA_OLD, PERSONA_NEW, 1)
    t3 = t2.replace('"已启用 · 范围待匹配"','"已启用·\\(activePersona?.name ?? "未命名")"')
    t4 = t3.replace('"清单同时只启用一份。是否实际匹配还取决于正文、目标和模型筛选。"',
                    '"清单同时只启用一份。目标与模型筛选在「编辑」页配置。"')
    f.write_text(t4, encoding='utf-8'); log('[07] armed+Label+副标题 ✓'); return True

def ensure_rootfs_placeholder(upstream):
    """prepare_alpine_rootfs.sh 失败时，xcodebuild 会因 alpine-rootfs.zip 缺失而 lstat 报错。
    这里预建一个最小合法 zip，让编译通过；终端会自动降级到 app-native 模式。"""
    tgt = upstream/'deps'/'resources'/'alpine-rootfs.zip'
    if tgt.exists():
        log('rootfs zip 已存在（%d 字节）' % tgt.stat().st_size); return False
    tgt.parent.mkdir(parents=True, exist_ok=True)
    try:
        with zipfile.ZipFile(tgt, 'w', zipfile.ZIP_DEFLATED) as z:
            z.writestr('PLACEHOLDER.txt',
                'alpine rootfs unavailable (prepare_alpine_rootfs.sh failed).\n'
                'Terminal falls back to app-native mode.\n'
                'This placeholder exists so xcodebuild lstat succeeds.\n')
        log('预建占位 alpine-rootfs.zip → %s' % tgt)
        return True
    except OSError as e:
        warn('预建 rootfs 占位失败：%s' % e); return False

def stage_binaries(kit, targets):
    src_dir = kit/'shared'/'bin'; staged=0
    for out in targets:
        out.mkdir(parents=True, exist_ok=True)
        for name in BINARIES:
            s = src_dir/name
            if not s.exists(): warn('缺 shared/bin/%s' % name); continue
            shutil.copy2(s, out/name)
            try: (out/name).chmod(0o755)
            except OSError: pass
            staged+=1
    log('二进制暂存 %d 份' % staged)

def build_template(kit, targets):
    eng = kit/'features'/'04-hook-compiler'/'src'/'Engine'
    m, stub = eng/'FuckEngine.m', eng/'FuckEngineStub.m'
    if not m.exists() or not stub.exists(): warn('缺 FuckEngine 源码'); return False
    if shutil.which('xcrun') is None: warn('无 xcrun'); return False
    try:
        sdk = subprocess.run(['xcrun','--sdk','iphoneos','--show-sdk-path'],capture_output=True,text=True,check=True).stdout.strip()
    except (subprocess.CalledProcessError,OSError) as e: warn('SDK 失败：%s' % e); return False
    built=False
    for out in targets:
        o = out/'FuckEngine.dylib'
        cmd = ['xcrun','-sdk','iphoneos','clang','-arch','arm64','-miphoneos-version-min=16.0',
               '-dynamiclib','-fobjc-arc','-Os','-isysroot',sdk,'-framework','Foundation',
               '-install_name','@rpath/FuckEngine.dylib','-o',str(o),str(m),str(stub)]
        r = subprocess.run(cmd, capture_output=True, text=True)
        if r.returncode != 0: warn('模板编译失败（不阻断）:\n%s' % (r.stderr or '')[-800:]); return False
        try: o.chmod(0o755)
        except OSError: pass
        v = subprocess.run(['xcrun','-sdk','iphoneos','llvm-objdump','--macho','-h',str(o)],capture_output=True,text=True)
        if '__fuckeng_hk' not in v.stdout: warn('%s 缺 __fuckeng_hk' % o); return False
        log('模板 → %s' % o); built=True
    return built

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--upstream', required=True)
    ap.add_argument('--repo', required=True)
    a = ap.parse_args()
    upstream = pathlib.Path(a.upstream); kit = pathlib.Path(a.repo).resolve()
    ios = upstream/'src'/'ios'; dest = ios/'iSH'/'Terminal'/'ModKit'
    if not ios.exists(): fail('找不到 src/ios')
    dest.mkdir(parents=True, exist_ok=True)
    targets = [dest/'ReverseBin']
    dm = ios/'default_mount'
    if dm.is_dir(): targets.append(dm/'ReverseBin'); log('发现 default_mount')
    else: warn('无 default_mount')
    ensure_rootfs_placeholder(upstream)
    copy_build_files(kit,dest)
    copy_upstream_verbatim(kit,dest)
    copy_verbatim(kit,dest)
    patch_integration(dest)
    patch_dispatch_list(ios)
    patch_persona(dest)
    stage_binaries(kit,targets)
    build_template(kit,targets)
    print()
    log('ModKit %d 个 Swift 文件' % len(list(dest.glob('*.swift'))))
    log('入口 13 项，排除 02/06/10/12/14')

if __name__ == '__main__':
    main()

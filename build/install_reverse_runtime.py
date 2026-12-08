#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""install_reverse_runtime.py — 由 integrate_latest.py 在末尾调用。

构建范围：01 / 04 / 06 / 08 / 09 / 12 / 13。
已排除：02 kfd（版本墙 + 与 TrollStore 重复）、14 品牌（牵连三个 appex 的 bundle id）。
10 云备份不参与构建（等价 apk add rclone）。

08 反检测的接线点：src/ios/Agent/BrowserUse/BrowserUseManager.swift 的
makeWebView(...) 里 `config.userContentController.addUserScript(printBridgeScript())`
之后追加 StealthJS 的 WKUserScript。该锚点在全仓库唯一（另一处是
desktopViewportScript，行不同）。

06/09 不走 MMK 前缀改名：06 内含嵌套声明 Action/Request/Options/State，
integrate_latest.py 的 re.findall 不分层级会把它们抓进 names，导致
@State → @MMKState、NWProtocolTCP.Options() → NWProtocolTCP.MMKOptions()。

用法: python3 build/install_reverse_runtime.py --upstream <源码根> --repo <kit 根>
"""

import argparse
import pathlib
import re
import shutil
import subprocess

# 全部要暂存进 App 的二进制。
# 依赖链（@executable_path，必须同目录）：
#   ct_bypass        → libcrypto.3 → libiosexec.1
#   install_name_tool → libiosexec.1 + libxar.1（libxar.1 又依赖 libcrypto.3 + libiosexec.1）
BINARIES = [
    'opainject',
    'ldid',
    'decrypt_helper.dylib',
    'AVCodec.dylib',
    'ct_bypass',
    'libcrypto.3.dylib',
    'libiosexec.1.dylib',
    'libxar.1.dylib',
    'insert_dylib',
    'optool',
    'install_name_tool',
    'trollstorehelper',
]

VERBATIM_MODULES = [
    ('06-mitm-proxy', 'src'),
    ('08-stealth-js', 'src'),
    ('09-relay-quota', 'src'),
]

IMPORT_RULES = [
    ('Combine', [r'\bObservableObject\b', r'@Published\b', r'\bPassThroughSubject\b',
                 r'\bCurrentValueSubject\b', r'\bAnyCancellable\b']),
    ('Security', [r'\bSecItem\w+', r'\bkSec\w+', r'\bSecCertificate\w*', r'\bSecTrust\w*',
                  r'\bSecKey\w*', r'\bsec_protocol_\w+']),
    ('Network', [r'\bNWListener\b', r'\bNWConnection\b', r'\bNWParameters\b',
                 r'\bNWProtocol\w+', r'\bNWEndpoint\b']),
    ('CryptoKit', [r'\bAES\.GCM\b', r'\bHMAC<', r'\bInsecure\.', r'\bSHA256\.hash\b']),
]

WEBVIEW_ANCHOR = '        config.userContentController.addUserScript(printBridgeScript())'
WEBVIEW_PATCH = '''        config.userContentController.addUserScript(printBridgeScript())

        // [minis-mod-kit] 08 反检测：按开关注入反指纹脚本（canvas/WebGL/Audio/WebRTC/
        // permissions/chrome）。固定 seed，同一设备同一站点噪点稳定，避免会话间指纹漂移。
        if StealthJS.isEnabled {
            config.userContentController.addUserScript(
                WKUserScript(source: StealthJS.makeScript(),
                             injectionTime: .atDocumentStart,
                             forMainFrameOnly: false))
        }'''


def log(m):
    print('[*] ' + m, flush=True)


def warn(m):
    print('[!] ' + m, flush=True)


def fail(m):
    print('[x] ' + m, flush=True)
    raise SystemExit(2)


def patch(path, old_anchors, new, label, required=True):
    if isinstance(old_anchors, str):
        old_anchors = [old_anchors]
    if not path.exists():
        if required:
            fail('缺文件 %s' % path)
        warn('%s 跳过：文件不存在' % label)
        return False
    text = path.read_text(encoding='utf-8')
    for a in old_anchors:
        if new in text and a not in text:
            log('%s 已是目标状态' % label)
            return False
    for a in old_anchors:
        if text.count(a) == 1:
            path.write_text(text.replace(a, new), encoding='utf-8')
            log('%s ✓' % label)
            return True
    if required:
        fail('%s 无唯一锚点（候选 %d 个）%s' % (label, len(old_anchors), path.name))
    warn('%s 未命中锚点，跳过（降级但可编译）%s' % (label, path.name))
    return False


def ensure_imports(path):
    src = path.read_text(encoding='utf-8')
    imports = set(re.findall(r'^import\s+(\w+)', src, re.M))
    body = re.sub(r'//[^\n]*', '', src)
    body = re.sub(r'/\*[\s\S]*?\*/', '', body)
    body = re.sub(r'"(?:\\.|[^"\\])*"', '""', body)
    needed = [m for m, pats in IMPORT_RULES
              if m not in imports and any(re.search(p, body) for p in pats)]
    if needed:
        path.write_text(''.join('import %s\n' % m for m in needed) + src, encoding='utf-8')
    return needed


def copy_sources(kit, dest):
    for name in ('ModKitReverseTools.swift', 'ModKitBundleLocator.swift'):
        src = kit / 'build' / name
        if not src.exists():
            fail('缺 %s' % src)
        (dest / name).write_text(src.read_text(encoding='utf-8'), encoding='utf-8')
        log('拷入 %s' % name)


def copy_verbatim(kit, dest):
    total = fixed = 0
    for module, sub in VERBATIM_MODULES:
        root = kit / 'features' / module / sub
        if not root.exists():
            warn('缺目录 %s，跳过 %s' % (root, module))
            continue
        for i, swift in enumerate(sorted(root.rglob('*.swift'))):
            target = dest / ('v%02d_%s_%s' % (i, module.split('-')[0], swift.name))
            target.write_text(swift.read_text(encoding='utf-8'), encoding='utf-8')
            total += 1
            added = ensure_imports(target)
            if added:
                fixed += 1
                log('补 import %s → %s' % (','.join(added), target.name))
    log('06/08/09 共 %d 个文件，其中 %d 个补了 import' % (total, fixed))


LIBPROC_OLD = '''    @_silgen_name("proc_listallpids")
    private static func proc_listallpids(_ buffer: UnsafeMutableRawPointer?, _ buffersize: Int32) -> Int32

    @_silgen_name("proc_pidpath")
    private static func proc_pidpath(_ pid: Int32, _ buffer: UnsafeMutableRawPointer?, _ buffersize: UInt32) -> Int32'''

LIBPROC_NEW = '''    private typealias ListAllFn = @convention(c) (UnsafeMutableRawPointer?, Int32) -> Int32
    private typealias PidPathFn = @convention(c) (Int32, UnsafeMutableRawPointer?, UInt32) -> Int32

    private static let rtldDefault = UnsafeMutableRawPointer(bitPattern: -2)

    private static let proc_listallpids: ListAllFn = {
        guard let sym = dlsym(rtldDefault, "proc_listallpids") else {
            return { _, _ in -1 }
        }
        return unsafeBitCast(sym, to: ListAllFn.self)
    }()

    private static let proc_pidpath: PidPathFn = {
        guard let sym = dlsym(rtldDefault, "proc_pidpath") else {
            return { _, _, _ in -1 }
        }
        return unsafeBitCast(sym, to: PidPathFn.self)
    }()'''


def patch_runtime(dest):
    f = dest / 'ModKitReverseTools.swift'
    patch(f, LIBPROC_OLD, LIBPROC_NEW, label='[符号绑定] libproc 改 dlsym')
    patch(f, ['            bundle.appendingPathComponent("ReverseBin/\\(templateName).dylib"),',
              '            bundle.appendingPathComponent("\\(templateName).dylib"),'],
          '            bundle.appendingPathComponent("ReverseBin/\\(templateName).dylib"),\n'
          '            ModKitBundleLocator.locate("\\(templateName).dylib") ?? "",',
          label='[查找] 模板 dylib', required=False)
    patch(f, '            bundle.appendingPathComponent("ReverseBin/ldid"),',
          '            bundle.appendingPathComponent("ReverseBin/ldid"),\n'
          '            ModKitBundleLocator.locate("ldid") ?? "",',
          label='[查找] ldid', required=False)
    patch(f, '            bundle.appendingPathComponent("ReverseBin/opainject"),',
          '            bundle.appendingPathComponent("ReverseBin/opainject"),\n'
          '            ModKitBundleLocator.locate("opainject") ?? "",',
          label='[查找] opainject', required=False)
    patch(f, '        guard FileManager.default.isExecutableFile(atPath: executable) else {',
          '        if !FileManager.default.isExecutableFile(atPath: executable) {\n'
          '            _ = try? FileManager.default.setAttributes(\n'
          '                [.posixPermissions: 0o755], ofItemAtPath: executable)\n'
          '        }\n'
          '        guard FileManager.default.isExecutableFile(atPath: executable) else {',
          label='[执行位] chmod 兜底', required=False)


TOOL_DEFS = (
    '        result.append(AgentToolDefinition(name:"hook_compile",'
    'description:"把 hook 配置写进模板 dylib 的 __DATA,__fuckeng_hk 并签名。'
    'hooks 是 JSON 数组，每项含 className / methodName / isClassMethod / hookType。'
    'hookType: logMethod | returnConstant | blockMethod | modifyProperty | flexOverride | methodSwizzle。",'
    'parameters:["tool_title":title,"hooks":string("JSON array of hook objects"),'
    '"name":string("Output dylib name, default HookPayload")],required:["tool_title","hooks"]))\n'
    '        result.append(AgentToolDefinition(name:"dylib_inject",'
    'description:"把 dylib 注入已运行的目标 App。先确认目标 App 正在运行。mode 默认 clean。",'
    'parameters:["tool_title":title,"dylib_path":string("Absolute path to the .dylib"),'
    '"bundle_id":string("Target app bundle identifier"),"mode":string("clean | standard")],'
    'required:["tool_title","dylib_path","bundle_id"]))\n'
)

DISPATCH = (
    '        if name == "hook_compile" {\n'
    '            let hooks = (args["hooks"] as? String) ?? ""\n'
    '            let outputName = (args["name"] as? String) ?? "HookPayload"\n'
    '            let built = try ModKitHookCompiler.build(hooksJSON: hooks, name: outputName)\n'
    '            return "产物路径：\\(built.path)\\n共 \\(built.count) 条 hook，签名：'
    '\\(built.signed ? "ldid 已签" : "未签（交给 TrollStore）")"\n'
    '        }\n'
    '        if name == "dylib_inject" {\n'
    '            let dylib = try need("dylib_path")\n'
    '            let bundleID = try need("bundle_id")\n'
    '            let mode = (args["mode"] as? String) ?? "clean"\n'
    '            return try ModKitInjector.inject(dylibPath: dylib, bundleID: bundleID, mode: mode)\n'
    '        }\n'
)

SETTINGS_ANCHOR = '            NavigationLink("思维注入") { ModKitPersonaView() }'
SETTINGS_NEW = (
    '            NavigationLink("思维注入") { ModKitPersonaView() }\n'
    '            NavigationLink("抓包代理") { ProxySettingsView() }\n'
    '            NavigationLink("中转站与额度") { RelaySettingsView() }'
)


def patch_integration(dest):
    f = dest / 'ModKitIntegration.swift'
    if not f.exists():
        fail('缺 ModKitIntegration.swift（integrate_latest.py 必须先跑）')
    patch(f, '        return result\n    }\n}',
          TOOL_DEFS + '        return result\n    }\n}',
          label='[工具定义] hook_compile / dylib_inject')
    patch(f, '        if name == "github" {',
          DISPATCH + '        if name == "github" {',
          label='[分发] hook_compile / dylib_inject')
    patch(f, SETTINGS_ANCHOR, SETTINGS_NEW,
          label='[设置页] 抓包代理 + 中转站', required=False)


def patch_dispatch_list(ios):
    patch(ios / 'Agent' / 'Chat' / 'AIChatViewModel+ConcurrentTools.swift',
          'case "github", "host_access", "host_file", "r2_execute", "binutils_query", "file_query":',
          'case "github", "host_access", "host_file", "r2_execute", "binutils_query", "file_query",\n'
          '             "hook_compile", "dylib_inject":',
          label='[分发列表] ConcurrentTools')


def patch_webview(ios):
    """08 反检测接线：把 StealthJS 挂进浏览器 WebView 的 userContentController。"""
    patch(ios / 'Agent' / 'BrowserUse' / 'BrowserUseManager.swift',
          WEBVIEW_ANCHOR, WEBVIEW_PATCH,
          label='[08 反检测] WebView 注入', required=False)


def stage_binaries(kit, targets):
    src_dir = kit / 'shared' / 'bin'
    staged = 0
    for out_dir in targets:
        out_dir.mkdir(parents=True, exist_ok=True)
        for name in BINARIES:
            src = src_dir / name
            if not src.exists():
                warn('缺 shared/bin/%s' % name)
                continue
            dst = out_dir / name
            shutil.copy2(src, dst)
            try:
                dst.chmod(0o755)
            except OSError:
                pass
            staged += 1
        log('暂存到 %s' % out_dir)
    log('二进制暂存 %d 份（应为 %d × %d 落点）' % (staged, len(BINARIES), len(targets)))


def build_template(kit, targets):
    engine = kit / 'features' / '04-hook-compiler' / 'src' / 'Engine'
    m_file, stub = engine / 'FuckEngine.m', engine / 'FuckEngineStub.m'
    if not m_file.exists() or not stub.exists():
        warn('缺 FuckEngine 源码，跳过模板编译')
        return False
    if shutil.which('xcrun') is None:
        warn('无 xcrun，跳过模板编译')
        return False
    try:
        sdk = subprocess.run(['xcrun', '--sdk', 'iphoneos', '--show-sdk-path'],
                             capture_output=True, text=True, check=True).stdout.strip()
    except (subprocess.CalledProcessError, OSError) as exc:
        warn('取 SDK 失败：%s' % exc)
        return False

    built = None
    for out_dir in targets:
        out = out_dir / 'FuckEngine.dylib'
        cmd = ['xcrun', '-sdk', 'iphoneos', 'clang',
               '-arch', 'arm64', '-miphoneos-version-min=16.0',
               '-dynamiclib', '-fobjc-arc', '-Os',
               '-isysroot', sdk, '-framework', 'Foundation',
               '-install_name', '@rpath/FuckEngine.dylib',
               '-o', str(out), str(m_file), str(stub)]
        r = subprocess.run(cmd, capture_output=True, text=True)
        if r.returncode != 0:
            warn('模板编译失败（不阻断）：\n%s' % (r.stderr or '')[-1200:])
            return False
        try:
            out.chmod(0o755)
        except OSError:
            pass
        v = subprocess.run(['xcrun', '-sdk', 'iphoneos', 'llvm-objdump',
                            '--macho', '-h', str(out)], capture_output=True, text=True)
        if '__fuckeng_hk' not in v.stdout:
            warn('%s 缺 __fuckeng_hk' % out)
            return False
        built = out
        log('编译模板 → %s' % out)
    return built is not None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--upstream', required=True)
    ap.add_argument('--repo', required=True)
    a = ap.parse_args()

    upstream = pathlib.Path(a.upstream)
    kit = pathlib.Path(a.repo).resolve()
    ios = upstream / 'src' / 'ios'
    dest = ios / 'iSH' / 'Terminal' / 'ModKit'
    if not ios.exists():
        fail('找不到上游 src/ios')
    dest.mkdir(parents=True, exist_ok=True)

    targets = [dest / 'ReverseBin']
    dm = ios / 'default_mount'
    if dm.is_dir():
        targets.append(dm / 'ReverseBin')
        log('发现 default_mount，作为第二落点')
    else:
        warn('无 src/ios/default_mount，仅同步组落点')

    copy_sources(kit, dest)
    copy_verbatim(kit, dest)
    patch_runtime(dest)
    patch_integration(dest)
    patch_dispatch_list(ios)
    patch_webview(ios)
    stage_binaries(kit, targets)
    build_template(kit, targets)

    print()
    log('ModKit 共 %d 个 Swift 文件' % len(list(dest.glob('*.swift'))))
    log('启用：01 注入 / 04 Hook / 06 抓包 / 08 反检测 / 09 中转站 / 12 脱壳 / 13 自签')
    log('排除：02 kfd、14 品牌；10 由 apk add rclone 提供')


if __name__ == '__main__':
    main()

#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""install_reverse_runtime.py — 由 integrate_latest.py 在末尾调用。

补入 01 / 04 / 06 / 08 / 09 / 12 / 13（02 kfd 与 14 品牌按需求排除）。

处理顺序：
  1. 拷 build/ModKitReverseTools.swift + ModKitBundleLocator.swift
  2. 逐字拷 06 / 08 / 09 的 src，并按符号自动补 import（见 ensure_imports）
  3. 补丁：资源查找接 locator、执行位兜底、libproc 绑定改 dlsym
  4. 补丁：01/04 工具定义 + 分发；06/09 设置页入口；ConcurrentTools case 列表
  5. 暂存二进制 + 编译 FuckEngine 模板 dylib

为什么 06/09 不能走 MMK 前缀改名：
  06 里有嵌套声明 Action / Request / Options / State。integrate_latest.py 的
  re.findall 不分层级，会把它们抓进 names，随后全文件替换命中
      @State                   → @MMKState
      NWProtocolTCP.Options()  → NWProtocolTCP.MMKOptions()
  两者都直接编译失败。三个模块自包含，逐字拷贝即可。

为什么用 dlsym 而不是 @_silgen_name：
  @_silgen_name 是编译器内部属性，作用在类型内的静态方法上行为未定义；
  libproc 的 proc_listallpids / proc_pidpath 用 RTLD_DEFAULT 查符号更稳。

用法: python3 build/install_reverse_runtime.py --upstream <源码根> --repo <kit 根>
"""

import argparse
import pathlib
import re
import shutil
import subprocess

BINARIES = [
    'opainject', 'ldid',
    'decrypt_helper.dylib', 'AVCodec.dylib',
    'ct_bypass', 'insert_dylib', 'optool', 'install_name_tool', 'trollstorehelper',
]

VERBATIM_MODULES = [
    ('06-mitm-proxy', 'src'),
    ('08-stealth-js', 'src'),
    ('09-relay-quota', 'src'),
]

# 符号 -> 需要 import 的模块。自动补齐，避免"漏 import"型编译失败。
IMPORT_RULES = [
    ('Combine', [r'\bObservableObject\b', r'@Published\b', r'\bPassThroughSubject\b',
                 r'\bCurrentValueSubject\b', r'\bAnyCancellable\b']),
    ('Security', [r'\bSecItem\w+', r'\bkSec\w+', r'\bSecCertificate\w*', r'\bSecTrust\w*',
                  r'\bSecKey\w*', r'\bsec_protocol_\w+']),
    ('Network', [r'\bNWListener\b', r'\bNWConnection\b', r'\bNWParameters\b',
                 r'\bNWProtocol\w+', r'\bNWEndpoint\b']),
    ('CryptoKit', [r'\bAES\.GCM\b', r'\bHMAC<\b', r'\bInsecure\.', r'\bSHA256\.hash\b']),
]


def log(msg):
    print('[*] ' + msg, flush=True)


def warn(msg):
    print('[!] ' + msg, flush=True)


def fail(msg):
    print('[x] ' + msg, flush=True)
    raise SystemExit(2)


def patch(path, old_anchors, new, label, required=True):
    if isinstance(old_anchors, str):
        old_anchors = [old_anchors]
    if not path.exists():
        if required:
            fail('缺文件 %s' % path)
        warn('%s 跳过：文件不存在 %s' % (label, path))
        return False
    text = path.read_text(encoding='utf-8')
    for anchor in old_anchors:
        if new in text and anchor not in text:
            log('%s 已是目标状态，跳过' % label)
            return False
    for anchor in old_anchors:
        if text.count(anchor) == 1:
            path.write_text(text.replace(anchor, new), encoding='utf-8')
            log('%s ✓' % label)
            return True
    if required:
        fail('%s 找不到唯一锚点（候选 %d 个），需人工确认 %s'
             % (label, len(old_anchors), path.name))
    warn('%s 未命中锚点，跳过（降级但可编译）' % label)
    return False


# ---------------------------------------------------------------- import 补齐

def ensure_imports(path):
    """按代码里实际出现的符号补 import，返回补了哪些。"""
    src = path.read_text(encoding='utf-8')
    imports = set(re.findall(r'^import\s+(\w+)', src, re.M))
    body = re.sub(r'//[^\n]*', '', src)
    body = re.sub(r'/\*[\s\S]*?\*/', '', body)
    body = re.sub(r'"(?:\\.|[^"\\])*"', '""', body)

    needed = []
    for module, pats in IMPORT_RULES:
        if module in imports:
            continue
        if any(re.search(p, body) for p in pats):
            needed.append(module)
    if not needed:
        return []

    lines = ['import %s\n' % m for m in needed]
    path.write_text(''.join(lines) + src, encoding='utf-8')
    return needed


# ---------------------------------------------------------------- 拷源码

def copy_sources(kit, dest):
    for name in ('ModKitReverseTools.swift', 'ModKitBundleLocator.swift'):
        src = kit / 'build' / name
        if not src.exists():
            fail('缺 %s' % src)
        (dest / name).write_text(src.read_text(encoding='utf-8'), encoding='utf-8')
        log('拷入 %s' % name)


def copy_verbatim(kit, dest):
    total, fixed = 0, 0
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


# ---------------------------------------------------------------- 打补丁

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

    patch(f,
          ['            bundle.appendingPathComponent("ReverseBin/\\(templateName).dylib"),',
           '            bundle.appendingPathComponent("\\(templateName).dylib"),'],
          '            bundle.appendingPathComponent("ReverseBin/\\(templateName).dylib"),\n'
          '            ModKitBundleLocator.locate("\\(templateName).dylib") ?? "",',
          label='[查找] 模板 dylib', required=False)

    patch(f,
          '            bundle.appendingPathComponent("ReverseBin/ldid"),',
          '            bundle.appendingPathComponent("ReverseBin/ldid"),\n'
          '            ModKitBundleLocator.locate("ldid") ?? "",',
          label='[查找] ldid', required=False)

    patch(f,
          '            bundle.appendingPathComponent("ReverseBin/opainject"),',
          '            bundle.appendingPathComponent("ReverseBin/opainject"),\n'
          '            ModKitBundleLocator.locate("opainject") ?? "",',
          label='[查找] opainject', required=False)

    patch(f,
          '        guard FileManager.default.isExecutableFile(atPath: executable) else {',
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
    '\\(built.signed ? "ldid 已签" : "未签（交给 TrollStore）")\\n\\n'
    '下一步可直接调用 dylib_inject：\\n  dylib_path = \\(built.path)"\n'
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
        fail('缺 %s（integrate_latest.py 必须先跑）' % f)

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


# ---------------------------------------------------------------- 二进制

def stage_binaries(kit, targets):
    src_dir = kit / 'shared' / 'bin'
    staged = 0
    for out_dir in targets:
        out_dir.mkdir(parents=True, exist_ok=True)
        for name in BINARIES:
            src = src_dir / name
            if not src.exists():
                warn('缺 shared/bin/%s，跳过' % name)
                continue
            dst = out_dir / name
            shutil.copy2(src, dst)
            try:
                dst.chmod(0o755)
            except OSError:
                pass
            staged += 1
        log('暂存到 %s' % out_dir)
    log('二进制暂存 %d 份' % staged)


def build_template(kit, targets):
    engine = kit / 'features' / '04-hook-compiler' / 'src' / 'Engine'
    m_file = engine / 'FuckEngine.m'
    stub = engine / 'FuckEngineStub.m'
    if not m_file.exists() or not stub.exists():
        warn('缺 FuckEngine 源码，跳过模板编译')
        return False
    if shutil.which('xcrun') is None:
        warn('没有 xcrun（非 macOS），跳过模板编译')
        return False

    try:
        sdk = subprocess.run(['xcrun', '--sdk', 'iphoneos', '--show-sdk-path'],
                             capture_output=True, text=True, check=True).stdout.strip()
    except (subprocess.CalledProcessError, OSError) as exc:
        warn('取 iphoneos SDK 失败：%s' % exc)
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
        result = subprocess.run(cmd, capture_output=True, text=True)
        if result.returncode != 0:
            warn('模板编译失败（不阻断构建）：\n%s' % (result.stderr or '')[-1500:])
            return False
        try:
            out.chmod(0o755)
        except OSError:
            pass
        verify = subprocess.run(
            ['xcrun', '-sdk', 'iphoneos', 'llvm-objdump', '--macho', '-h', str(out)],
            capture_output=True, text=True)
        if '__fuckeng_hk' not in verify.stdout:
            warn('%s 里找不到 __fuckeng_hk' % out)
            return False
        built = out
        log('编译模板 → %s' % out)

    if built:
        log('FuckEngine.dylib 就绪（__DATA,__fuckeng_hk 64KB）')
    return built is not None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--upstream', required=True)
    ap.add_argument('--repo', required=True)
    args = ap.parse_args()

    upstream = pathlib.Path(args.upstream)
    kit = pathlib.Path(args.repo).resolve()
    ios = upstream / 'src' / 'ios'
    dest = ios / 'iSH' / 'Terminal' / 'ModKit'

    if not ios.exists():
        fail('找不到上游 src/ios：%s' % ios)
    dest.mkdir(parents=True, exist_ok=True)

    stage_targets = [dest / 'ReverseBin']
    default_mount = ios / 'default_mount'
    if default_mount.is_dir():
        stage_targets.append(default_mount / 'ReverseBin')
        log('发现 default_mount，作为第二落点')
    else:
        warn('没有 src/ios/default_mount，仅用同步组落点')

    copy_sources(kit, dest)
    copy_verbatim(kit, dest)
    patch_runtime(dest)
    patch_integration(dest)
    patch_dispatch_list(ios)
    stage_binaries(kit, stage_targets)
    build_template(kit, stage_targets)

    print()
    log('ModKit 目录共 %d 个 Swift 文件' % len(list(dest.glob('*.swift'))))
    log('启用：01 注入 / 04 Hook / 06 抓包 / 08 反检测 / 09 中转站 / 12 脱壳 / 13 自签')
    log('未启用：02 kfd、14 品牌；10 由 apk add rclone 提供')


if __name__ == '__main__':
    main()

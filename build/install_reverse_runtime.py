#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""install_reverse_runtime.py — 由 integrate_latest.py 末尾调用。

新增 5 项入口：01 动态注入器 / 04 Hook 编译器 / 13 自签工具包 /
               09 中转站 / 08 反检测脚本

设计原则
--------
1. **不拼接 Swift 字符串**：新增视图作为独立 .swift 文件写入同步组目录，
   由 Xcode 的 PBXFileSystemSynchronizedRootGroup 自动纳入编译。
2. **不改上游业务逻辑**：01/04 使用作者原封源码，ObjC 依赖由
   ModKitShim.swift 以纯 Swift 等价实现满足，无需 Bridging Header。
3. **最小补丁**：对 ModKitIntegration.swift 仅做三处必需插入
   （工具定义 / 分发分支 / 设置页入口）。
4. **幂等**：每处补丁用独立 marker 判断，可重复执行。
"""

import argparse
import pathlib
import re
import shutil
import subprocess
import zipfile

# ---------------------------------------------------------------- 常量

BINARIES = [
    'opainject', 'ldid',
    'decrypt_helper.dylib', 'AVCodec.dylib',
    'ct_bypass', 'libcrypto.3.dylib', 'libiosexec.1.dylib', 'libxar.1.dylib',
    'insert_dylib', 'optool', 'install_name_tool', 'trollstorehelper',
]

# 逐字拷贝、不加 MMK 前缀的模块
VERBATIM_MODULES = [
    ('08-stealth-js', 'src'),
    ('09-relay-quota', 'src'),
]

# 作者原封源码（01 / 04）
UPSTREAM_VERBATIM = [
    ('01-dynamic-injector', 'src/DynamicInjector.swift'),
    ('04-hook-compiler', 'src/HookKit.swift'),
    ('04-hook-compiler', 'src/Engine/FuckEngine.m'),
    ('04-hook-compiler', 'src/Engine/FuckEngineStub.m'),
]

CORE_FILES = ['ToolError.swift', 'POSIXRunner.swift', 'JailbreakRoot.swift']

# 我写的桥接文件（不含业务逻辑）
BRIDGE_FILES = [
    'ModKitReverseTools.swift',
    'ModKitBundleLocator.swift',
    'ModKitShim.swift',
]

# 新增视图：作为独立编译单元，不拼接
VIEWS_FILE = 'SettingsViews.swift'
VIEWS_TARGET = 'ModKitViews.swift'
VIEWS_HEADER = 'import Foundation\nimport SwiftUI\nimport UIKit\n\n'

IMPORT_RULES = [
    ('Combine', [r'\bObservableObject\b', r'@Published\b', r'\bPassThroughSubject\b',
                 r'\bCurrentValueSubject\b', r'\bAnyCancellable\b']),
    ('Security', [r'\bSecItem\w+', r'\bkSec\w+', r'\bSecCertificate\w*',
                  r'\bSecTrust\w*', r'\bSecKey\w*', r'\bsec_protocol_\w+']),
    ('Network', [r'\bNWListener\b', r'\bNWConnection\b', r'\bNWParameters\b',
                 r'\bNWProtocol\w+', r'\bNWEndpoint\b']),
    ('CryptoKit', [r'\bAES\.GCM\b', r'\bHMAC<', r'\bInsecure\.', r'\bSHA256\.hash\b']),
]

# ---------------------------------------------------------------- 日志

def log(msg):
    print('[*] ' + msg, flush=True)


def warn(msg):
    print('[!] ' + msg, flush=True)


def fail(msg):
    print('::error::FAIL: ' + msg, flush=True)
    print('[x] ' + msg, flush=True)
    raise SystemExit(2)


# ---------------------------------------------------------------- 补丁工具

def patch(path, old_anchors, new, label, marker=None, required=False):
    """在 path 中把 old_anchors 之一替换为 new。marker 用于幂等判断。"""
    if isinstance(old_anchors, str):
        old_anchors = [old_anchors]
    if marker is None:
        tail = [line.strip() for line in new.strip().splitlines() if line.strip()]
        marker = tail[-1] if tail else new.strip()

    if not path.exists():
        if required:
            fail('缺文件 %s' % path)
        warn('%s 跳过：%s 不存在' % (label, path.name))
        return False

    text = path.read_text(encoding='utf-8')
    if marker in text:
        log('%s 已打过，跳过' % label)
        return False

    for anchor in old_anchors:
        if text.count(anchor) == 1:
            path.write_text(text.replace(anchor, new), encoding='utf-8')
            log('%s ✓' % label)
            return True

    if required:
        fail('%s 无唯一锚点' % label)
    warn('%s 未命中锚点，跳过（不阻断）%s' % (label, path.name))
    return False


def ensure_imports(path):
    """按符号扫描补齐缺失的框架 import。"""
    src = path.read_text(encoding='utf-8')
    imports = set(re.findall(r'^import\s+(\w+)', src, re.M))
    body = re.sub(r'//[^\n]*', '', src)
    body = re.sub(r'/\*[\s\S]*?\*/', '', body)
    body = re.sub(r'"(?:\\.|[^"\\])*"', '""', body)
    needed = [
        module for module, patterns in IMPORT_RULES
        if module not in imports and any(re.search(p, body) for p in patterns)
    ]
    if needed:
        prefix = ''.join('import %s\n' % module for module in needed)
        path.write_text(prefix + src, encoding='utf-8')
    return needed


# ---------------------------------------------------------------- 文件拷贝

def copy_bridge_files(kit, dest):
    """我写的三个桥接文件。"""
    for name in BRIDGE_FILES:
        src = kit / 'build' / name
        if not src.exists():
            fail('缺 %s' % src)
        (dest / name).write_text(src.read_text(encoding='utf-8'), encoding='utf-8')
        log('拷入 %s' % name)


def copy_views_file(kit, dest):
    """新增视图作为独立编译单元写入同步组，不再拼接进 ModKitIntegration。"""
    src = kit / 'build' / VIEWS_FILE
    if not src.exists():
        fail('缺 %s' % src)
    body = src.read_text(encoding='utf-8')
    (dest / VIEWS_TARGET).write_text(VIEWS_HEADER + body, encoding='utf-8')
    log('独立视图 %s' % VIEWS_TARGET)


def copy_upstream_verbatim(kit, dest):
    """01/04 作者原封源码 + core 依赖，一字不改。"""
    count = 0
    for module, rel in UPSTREAM_VERBATIM:
        src = kit / 'features' / module / rel
        if not src.exists():
            warn('缺 %s' % src)
            continue
        (dest / ('upstream_' + src.name)).write_text(
            src.read_text(encoding='utf-8'), encoding='utf-8')
        count += 1
        log('原封 %s' % src.name)

    for name in CORE_FILES:
        src = kit / 'core' / name
        if not src.exists():
            warn('缺 core/%s' % name)
            continue
        (dest / ('core_' + name)).write_text(
            src.read_text(encoding='utf-8'), encoding='utf-8')
        count += 1
        log('原封 core/%s' % name)

    log('01/04 原封 + core 共 %d 文件' % count)


def copy_verbatim(kit, dest):
    """08/09 逐字拷贝，不加 MMK 前缀，自动补 import。"""
    total = fixed = 0
    for module, sub in VERBATIM_MODULES:
        root = kit / 'features' / module / sub
        if not root.exists():
            warn('缺目录 %s' % root)
            continue
        for index, swift in enumerate(sorted(root.rglob('*.swift'))):
            target = dest / ('v%02d_%s_%s' % (index, module.split('-')[0], swift.name))
            target.write_text(swift.read_text(encoding='utf-8'), encoding='utf-8')
            total += 1
            if ensure_imports(target):
                fixed += 1
                log('补 import → %s' % target.name)
    log('08/09 共 %d 文件，%d 补 import' % (total, fixed))


# ---------------------------------------------------------------- 补丁内容

TOOL_DEFS = (
    '        result.append(AgentToolDefinition(name:"hook_compile",'
    'description:"把 hook 配置写进模板 dylib 的 __DATA,__fuckeng_hk 并签名。'
    'hooks 是 JSON 数组，每项含 className/methodName/isClassMethod/hookType。",'
    'parameters:["tool_title":title,"hooks":string("JSON array"),'
    '"name":string("dylib name")],required:["tool_title","hooks"]))\n'
    '        result.append(AgentToolDefinition(name:"dylib_inject",'
    'description:"把 dylib 注入已运行的目标 App。mode 默认 clean。",'
    'parameters:["tool_title":title,"dylib_path":string("abs path"),'
    '"bundle_id":string("bundle id"),"mode":string("clean|standard")],'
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
    '                DynamicInjector.inject(dylibPath: dylib, bundleID: bundleID, mode: mode) { outcome in\n'
    '                    cont.resume(returning: outcome.message)\n'
    '                }\n'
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
    """对 ModKitIntegration.swift 只做三处必需插入。"""
    path = dest / 'ModKitIntegration.swift'
    if not path.exists():
        fail('缺 ModKitIntegration.swift')

    patch(path, '        return result\n    }\n}',
          TOOL_DEFS + '        return result\n    }\n}',
          label='[工具定义] hook_compile / dylib_inject',
          marker='name:"hook_compile"')

    patch(path, '        if name == "github" {',
          DISPATCH + '        if name == "github" {',
          label='[分发] hook_compile / dylib_inject',
          marker='if name == "hook_compile" {')

    patch(path, SETTINGS_ANCHOR, SETTINGS_NEW,
          label='[设置页] 5 个新入口',
          marker='NavigationLink("反检测脚本")')


NEW_CASE = (
    '        case "hook_compile", "dylib_inject":\n'
    '            do { toolOutput = try await modKitExecute(name: tu.name, args: toolArgs); toolSuccess = true }\n'
    '            catch { toolOutput = String(describing:error); toolSuccess = false }\n'
)


def patch_dispatch_list(ios):
    path = ios / 'Agent' / 'Chat' / 'AIChatViewModel+ConcurrentTools.swift'
    patch(path, '        case "shell_execute":',
          NEW_CASE + '        case "shell_execute":',
          label='[分发列表] hook_compile / dylib_inject',
          marker='case "hook_compile", "dylib_inject":')


PERSONA_OLD = ('    private var armed: Bool { store.enabled && '
               'store.personas.contains { $0.enabled && !$0.content.isEmpty } }')
PERSONA_NEW = (
    '    private var activePersona: MMKPersona? {\n'
    '        guard store.enabled else { return nil }\n'
    '        return store.personas.first { $0.enabled && !$0.content.isEmpty }\n'
    '    }\n'
    '    private var armed: Bool { activePersona != nil }'
)


def patch_persona_label(dest):
    """思维注入状态行：已启用 · 范围待匹配 → 已启用·<清单名>。"""
    files = sorted(dest.glob('*PersonaViews.swift'))
    if not files:
        warn('[07 UI] 未找到 PersonaViews 副本，跳过')
        return False

    path = files[0]
    text = path.read_text(encoding='utf-8')
    if 'activePersona' in text:
        log('[07 UI] 已处理过')
        return False
    if PERSONA_OLD not in text:
        warn('[07 UI] 未匹配 armed 定义，跳过')
        return False

    text = text.replace(PERSONA_OLD, PERSONA_NEW, 1)
    text = text.replace(
        '"已启用 · 范围待匹配"',
        '"已启用·\\(activePersona?.name ?? "未命名")"')
    text = text.replace(
        '"清单同时只启用一份。是否实际匹配还取决于正文、目标和模型筛选。"',
        '"清单同时只启用一份。目标与模型筛选在「编辑」页配置。"')

    path.write_text(text, encoding='utf-8')
    log('[07 UI] armed + Label + 副标题 三处同步 ✓')
    return True


# ---------------------------------------------------------------- 资源与模板

def ensure_rootfs_placeholder(upstream):
    """prepare_alpine_rootfs.sh 失败时 xcodebuild 会因 alpine-rootfs.zip
    缺失而 lstat 报错。预建最小合法 zip 让编译通过；终端自动降级为
    app-native 模式。"""
    target = upstream / 'deps' / 'resources' / 'alpine-rootfs.zip'
    if target.exists():
        log('rootfs zip 已存在（%d 字节）' % target.stat().st_size)
        return False

    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        with zipfile.ZipFile(target, 'w', zipfile.ZIP_DEFLATED) as archive:
            archive.writestr(
                'PLACEHOLDER.txt',
                'alpine rootfs unavailable (prepare_alpine_rootfs.sh failed).\n'
                'Terminal falls back to app-native mode.\n'
                'This placeholder exists so xcodebuild lstat succeeds.\n')
        log('预建占位 alpine-rootfs.zip → %s' % target)
        return True
    except OSError as exc:
        warn('预建 rootfs 占位失败：%s' % exc)
        return False


def stage_binaries(kit, targets):
    source_dir = kit / 'shared' / 'bin'
    staged = 0
    for out_dir in targets:
        out_dir.mkdir(parents=True, exist_ok=True)
        for name in BINARIES:
            src = source_dir / name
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
    log('二进制暂存 %d 份' % staged)


def build_template(kit, targets):
    """编译 FuckEngine.dylib（含 __DATA,__fuckeng_hk）。失败不阻断。"""
    engine = kit / 'features' / '04-hook-compiler' / 'src' / 'Engine'
    source, stub = engine / 'FuckEngine.m', engine / 'FuckEngineStub.m'
    if not source.exists() or not stub.exists():
        warn('缺 FuckEngine 源码，跳过模板编译')
        return False
    if shutil.which('xcrun') is None:
        warn('无 xcrun，跳过模板编译')
        return False

    try:
        sdk = subprocess.run(
            ['xcrun', '--sdk', 'iphoneos', '--show-sdk-path'],
            capture_output=True, text=True, check=True).stdout.strip()
    except (subprocess.CalledProcessError, OSError) as exc:
        warn('取 SDK 失败：%s' % exc)
        return False

    built = False
    for out_dir in targets:
        output = out_dir / 'FuckEngine.dylib'
        command = [
            'xcrun', '-sdk', 'iphoneos', 'clang',
            '-arch', 'arm64', '-miphoneos-version-min=16.0',
            '-dynamiclib', '-fobjc-arc', '-Os',
            '-isysroot', sdk, '-framework', 'Foundation',
            '-install_name', '@rpath/FuckEngine.dylib',
            '-o', str(output), str(source), str(stub),
        ]
        result = subprocess.run(command, capture_output=True, text=True)
        if result.returncode != 0:
            warn('模板编译失败（不阻断）：\n%s' % (result.stderr or '')[-800:])
            return False
        try:
            output.chmod(0o755)
        except OSError:
            pass
        verify = subprocess.run(
            ['xcrun', '-sdk', 'iphoneos', 'llvm-objdump', '--macho', '-h', str(output)],
            capture_output=True, text=True)
        if '__fuckeng_hk' not in verify.stdout:
            warn('%s 缺 __fuckeng_hk' % output)
            return False
        log('模板 → %s' % output)
        built = True

    return built


# ---------------------------------------------------------------- 主流程

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--upstream', required=True)
    parser.add_argument('--repo', required=True)
    args = parser.parse_args()

    upstream = pathlib.Path(args.upstream)
    kit = pathlib.Path(args.repo).resolve()
    ios = upstream / 'src' / 'ios'
    dest = ios / 'iSH' / 'Terminal' / 'ModKit'

    if not ios.exists():
        fail('找不到上游 src/ios')
    dest.mkdir(parents=True, exist_ok=True)

    targets = [dest / 'ReverseBin']
    default_mount = ios / 'default_mount'
    if default_mount.is_dir():
        targets.append(default_mount / 'ReverseBin')
        log('发现 default_mount，作为第二落点')
    else:
        warn('无 default_mount，仅同步组落点')

    ensure_rootfs_placeholder(upstream)
    copy_bridge_files(kit, dest)
    copy_views_file(kit, dest)
    copy_upstream_verbatim(kit, dest)
    copy_verbatim(kit, dest)
    patch_integration(dest)
    patch_dispatch_list(ios)
    patch_persona_label(dest)
    stage_binaries(kit, targets)
    build_template(kit, targets)

    print()
    log('ModKit 共 %d 个 Swift 文件' % len(list(dest.glob('*.swift'))))
    log('入口 13 项：宿主 / GitHub / 终端 / 上下文 / 单会话 / 逆向分析 /'
        ' 目标App / 思维注入 + 动态注入器 / Hook编译器 / 自签工具包 / 中转站 / 反检测脚本')
    log('排除：02 kfd、06 抓包、10 云备份、12 脱壳（并入 01）、14 品牌')


if __name__ == '__main__':
    main()

#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""install_reverse_runtime.py — 由 integrate_latest.py 在末尾调用。

补入 01 / 04 / 06 / 08 / 09 / 12 / 13（02 kfd 与 14 品牌按需求排除）：

  1. build/ModKitReverseTools.swift   → src/ios/iSH/Terminal/ModKit/
  2. build/ModKitBundleLocator.swift  → 同上
  3. ModKitReverseTools.swift         → 查找路径接 locator、可执行位兜底
  4. ModKitIntegration.swift          → 01/04 工具定义与分发 + 06/09 设置入口
  5. AIChatViewModel+ConcurrentTools.swift → 分发 case 列表补两个工具名
  6. features/06、08、09 的 src → 逐字拷入（不加 MMK 前缀）
  7. shared/bin 二进制                → <ModKit>/ReverseBin/ 与 src/ios/default_mount/ReverseBin/
  8. 编译 FuckEngine.dylib（64KB __DATA,__fuckeng_hk）→ 同上两处

为什么 06 / 08 / 09 不能走 integrate_latest.py 的 MMK 前缀改名：
  06-mitm-proxy 里有嵌套声明 Action / Request / Options / State，integrate_latest.py 的
  re.findall 会连嵌套的一起抓进 names，随后全文件替换会命中
      @State                   → @MMKState
      NWProtocolTCP.Options()  → NWProtocolTCP.MMKOptions()
  两者都直接编译失败。这三个模块本身自包含，逐字拷贝即可。

09 的撞名核查（对已装包符号表）：
  RelayAccount / RelayStore / RelayClient / RelayTokenStore / RelaySettingsView
  RelayAccountEditor  → 上游全部 0 处
  RelayError          → 上游仅 1 处，是 Tailscale 的 metricSendPeerRelayError 子串
  RelayQuota          → 上游 126 处全部是 RelayQuotaAdapter 的子串，不冲突
  Payload             → 嵌套在 RelayTokenStore 内，不参与顶层命名

用法: python3 build/install_reverse_runtime.py --upstream <源码根> --repo <kit 根>
"""

import argparse
import pathlib
import shutil
import subprocess

# 02 kfd 与 14 品牌不做，对应二进制不进包
BINARIES = [
    'opainject',              # 01 注入器
    'ldid',                   # 04 签名器
    'decrypt_helper.dylib',   # 12 脱壳
    'AVCodec.dylib',          # 12 脱壳
    'ct_bypass',              # 13 CoreTrust
    'insert_dylib',           # 13 静态注入
    'optool',                 # 13 静态注入
    'install_name_tool',      # 13 改 install_name
    'trollstorehelper',       # 13 应用内装包
]

# 逐字拷贝，不加 MMK 前缀（原因见文件头）
VERBATIM_MODULES = [
    ('06-mitm-proxy', 'src'),
    ('08-stealth-js', 'src'),
    ('09-relay-quota', 'src'),
]


def log(msg):
    print('[*] ' + msg, flush=True)


def warn(msg):
    print('[!] ' + msg, flush=True)


def fail(msg):
    print('[x] ' + msg, flush=True)
    raise SystemExit(2)


def patch(path, old_anchors, new, label, required=True):
    """按候选锚点列表依次尝试唯一替换。已改过则跳过。"""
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
    warn('%s 未命中锚点，跳过（功能降级但可编译）' % label)
    return False


# ---------------------------------------------------------------- 拷源码

def copy_sources(kit, dest):
    for name in ('ModKitReverseTools.swift', 'ModKitBundleLocator.swift'):
        src = kit / 'build' / name
        if not src.exists():
            fail('缺 %s' % src)
        (dest / name).write_text(src.read_text(encoding='utf-8'), encoding='utf-8')
        log('拷入 %s' % name)


def copy_verbatim(kit, dest):
    total = 0
    for module, sub in VERBATIM_MODULES:
        root = kit / 'features' / module / sub
        if not root.exists():
            warn('缺目录 %s，跳过 %s' % (root, module))
            continue
        for i, swift in enumerate(sorted(root.rglob('*.swift'))):
            target = dest / ('v%02d_%s_%s' % (i, module.split('-')[0], swift.name))
            target.write_text(swift.read_text(encoding='utf-8'), encoding='utf-8')
            total += 1
            log('逐字拷入 %s' % target.name)
    log('06/08/09 共 %d 个文件（未加 MMK 前缀）' % total)


# ---------------------------------------------------------------- 打补丁

def patch_runtime(dest):
    f = dest / 'ModKitReverseTools.swift'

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
        warn('没有 xcrun（非 macOS），跳过模板编译；hook_compile 会报缺模板')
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
    log('未启用：02 kfd、14 品牌（按需求排除）；10 由 apk add rclone 提供')


if __name__ == '__main__':
    main()

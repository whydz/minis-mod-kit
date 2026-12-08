#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""install_reverse_runtime.py — 在 integrate_latest.py 末尾被调用。

补齐 01 / 04 / 06 / 08 / 12 / 13：

  1. build/ModKitReverseTools.swift      → src/ios/iSH/Terminal/ModKit/
  2. build/ModKitBundleLocator.swift     → 生成（递归查包内资源，避免路径猜测）
  3. ModKitReverseTools.swift            → 三处候选列表接上 locator + 补 chmod 兜底
  4. ModKitIntegration.swift             → hook_compile / dylib_inject 定义与分发 + 抓包入口
  5. AIChatViewModel+ConcurrentTools.swift → 分发 case 列表补两个工具名
  6. features/06-mitm-proxy/src/*.swift、features/08-stealth-js/src/*.swift → 逐字拷入
  7. shared/bin 二进制                    → ModKit/ReverseBin/
  8. 编译 FuckEngine.dylib（64KB __DATA,__fuckeng_hk）→ ModKit/ReverseBin/

为什么 06 / 08 不能走 integrate_latest.py 的 MMK 前缀改名：
  06-mitm-proxy 里有嵌套声明 Action / Request / Options / State，integrate_latest.py 的
  re.findall 会连嵌套的一起抓进 names，随后全文件替换会命中
      @State                   → @MMKState
      NWProtocolTCP.Options()  → NWProtocolTCP.MMKOptions()
  两者都直接编译失败。06 / 08 本身自包含，逐字拷贝即可。

用法: python3 build/install_reverse_runtime.py --upstream <源码根> --repo <kit 根>
"""

import argparse
import pathlib
import shutil
import subprocess
import sys

WARN = '[warn]'


def log(msg):
    print('[*] ' + msg, flush=True)


def warn(msg):
    print('[!] ' + msg, flush=True)


def fail(msg):
    print('[x] ' + msg, flush=True)
    raise SystemExit(2)


def patch(path: pathlib.Path, old: str, new: str, *, label: str, required: bool = True):
    """锚点唯一替换；已改过则跳过；命中数不为 1 且 required 则报错。"""
    if not path.exists():
        if required:
            fail('缺文件 %s' % path)
        warn('%s 跳过：文件不存在 %s' % (label, path))
        return False
    text = path.read_text(encoding='utf-8')
    if new in text:
        log('%s 已是目标状态，跳过' % label)
        return False
    count = text.count(old)
    if count != 1:
        if required:
            fail('%s 锚点命中 %d 次（要求 1 次），需人工确认 %s' % (label, count, path.name))
        warn('%s 锚点命中 %d 次，跳过' % (label, count))
        return False
    path.write_text(text.replace(old, new), encoding='utf-8')
    log('%s ✓' % label)
    return True


# ---------------------------------------------------------------- 1. 运行时

def copy_runtime(kit: pathlib.Path, dest: pathlib.Path):
    src = kit / 'build' / 'ModKitReverseTools.swift'
    if not src.exists():
        fail('缺 %s' % src)
    (dest / 'ModKitReverseTools.swift').write_text(src.read_text(encoding='utf-8'), encoding='utf-8')
    log('拷入 ModKitReverseTools.swift')


LOCATOR = '''//
//  ModKitBundleLocator.swift
//  自动生成 — 递归在 App 包内按文件名查资源，避免依赖同步组的具体落盘路径。
//  GPL-3.0
//

import Foundation

public enum ModKitBundleLocator {
    private static var cache: [String: String] = [:]
    private static let lock = NSLock()

    /// 在 App 包内递归找 basename 匹配的可执行/资源，返回绝对路径
    public static func locate(_ name: String) -> String? {
        lock.lock()
        if let hit = cache[name] { lock.unlock(); return hit }
        lock.unlock()

        let root = Bundle.main.bundlePath
        let fm = FileManager.default
        var found: String?

        // 先试常见位置，避免全包遍历
        let quick = [
            "\\(root)/\\(name)",
            "\\(root)/ReverseBin/\\(name)",
            "\\(root)/Terminal/ModKit/ReverseBin/\\(name)",
            "\\(root)/Terminal/ReverseBin/\\(name)",
        ]
        for path in quick where fm.fileExists(atPath: path) {
            found = path
            break
        }

        if found == nil, let walker = fm.enumerator(atPath: root) {
            for case let rel as String in walker {
                guard (rel as NSString).lastPathComponent == name else { continue }
                let abs = root + "/" + rel
                if fm.fileExists(atPath: abs) { found = abs; break }
            }
        }

        if let found {
            lock.lock(); cache[name] = found; lock.unlock()
        }
        return found
    }
}
'''


def write_locator(dest: pathlib.Path):
    (dest / 'ModKitBundleLocator.swift').write_text(LOCATOR, encoding='utf-8')
    log('生成 ModKitBundleLocator.swift')


# -------------------------------------------- 2. 打补丁：查找路径 + chmod 兜底

def patch_runtime(dest: pathlib.Path):
    f = dest / 'ModKitReverseTools.swift'

    patch(f,
          '            bundle.appendingPathComponent("ReverseBin/\\(templateName).dylib"),',
          '            bundle.appendingPathComponent("ReverseBin/\\(templateName).dylib"),\n'
          '            ModKitBundleLocator.locate("\\(templateName).dylib") ?? "",',
          label='[2a] 模板 dylib 查找接 locator')

    patch(f,
          '            bundle.appendingPathComponent("ReverseBin/ldid"),',
          '            bundle.appendingPathComponent("ReverseBin/ldid"),\n'
          '            ModKitBundleLocator.locate("ldid") ?? "",',
          label='[2b] ldid 查找接 locator')

    patch(f,
          '            bundle.appendingPathComponent("ReverseBin/opainject"),',
          '            bundle.appendingPathComponent("ReverseBin/opainject"),\n'
          '            ModKitBundleLocator.locate("opainject") ?? "",',
          label='[2c] opainject 查找接 locator')

    patch(f,
          '        guard FileManager.default.isExecutableFile(atPath: executable) else {',
          '        if !FileManager.default.isExecutableFile(atPath: executable) {\n'
          '            _ = try? FileManager.default.setAttributes(\n'
          '                [.posixPermissions: 0o755], ofItemAtPath: executable)\n'
          '        }\n'
          '        guard FileManager.default.isExecutableFile(atPath: executable) else {',
          label='[2d] 可执行位兜底 chmod')


# ------------------------------------------------ 3. 逐字拷入 06 / 08

VERBATIM = [
    ('06-mitm-proxy', 'src'),
    ('08-stealth-js', 'src'),
]


def copy_verbatim(kit: pathlib.Path, dest: pathlib.Path):
    total = 0
    for module, sub in VERBATIM:
        root = kit / 'features' / module / sub
        if not root.exists():
            warn('缺目录 %s，跳过 %s' % (root, module))
            continue
        for i, swift in enumerate(sorted(root.rglob('*.swift'))):
            target = dest / ('v%02d_%s_%s' % (i, module.split('-')[0], swift.name))
            target.write_text(swift.read_text(encoding='utf-8'), encoding='utf-8')
            total += 1
            log('逐字拷入 %s' % target.name)
    log('06/08 共 %d 个文件（未加 MMK 前缀）' % total)
    return total


# ------------------------------------------------ 4. ModKitIntegration 补丁

TOOL_DEFS = '''        result.append(AgentToolDefinition(name:"hook_compile",description:"把 hook 配置写进模板 dylib 的 __DATA,__fuckeng_hk 并签名。hooks 是 JSON 数组，每项含 className / methodName / isClassMethod / hookType。hookType: logMethod | returnConstant | blockMethod | modifyProperty | flexOverride | methodSwizzle。",parameters:["tool_title":title,"hooks":string("JSON array of hook objects"),"name":string("Output dylib name, default HookPayload")],required:["tool_title","hooks"]))
        result.append(AgentToolDefinition(name:"dylib_inject",description:"把 dylib 注入已运行的目标 App。先确认目标 App 正在运行。mode 默认 clean。",parameters:["tool_title":title,"dylib_path":string("Absolute path to the .dylib"),"bundle_id":string("Target app bundle identifier"),"mode":string("clean | standard")],required:["tool_title","dylib_path","bundle_id"]))
'''

DISPATCH = '''        if name == "hook_compile" {
            let hooks = (args["hooks"] as? String) ?? ""
            let outputName = (args["name"] as? String) ?? "HookPayload"
            let built = try ModKitHookCompiler.build(hooksJSON: hooks, name: outputName)
            return "产物路径：\\(built.path)\\n共 \\(built.count) 条 hook，签名：\\(built.signed ? "ldid 已签" : "未签（交给 TrollStore）")\\n\\n下一步可直接调用 dylib_inject：\\n  dylib_path = \\(built.path)"
        }
        if name == "dylib_inject" {
            let dylib = try need("dylib_path")
            let bundleID = try need("bundle_id")
            let mode = (args["mode"] as? String) ?? "clean"
            return try ModKitInjector.inject(dylibPath: dylib, bundleID: bundleID, mode: mode)
        }
'''


def patch_integration(dest: pathlib.Path):
    f = dest / 'ModKitIntegration.swift'
    if not f.exists():
        fail('缺 %s（integrate_latest.py 必须先跑）' % f)

    patch(f, '        return result\n    }\n}', TOOL_DEFS + '        return result\n    }\n}',
          label='[3a] hook_compile/dylib_inject 工具定义')

    patch(f, '        if name == "github" {', DISPATCH + '        if name == "github" {',
          label='[3b] hook_compile/dylib_inject 分发')

    patch(f, '            NavigationLink("思维注入") { ModKitPersonaView() }',
          '            NavigationLink("思维注入") { ModKitPersonaView() }\n'
          '            NavigationLink("抓包代理") { ProxySettingsView() }',
          label='[3c] 抓包代理设置入口', required=False)


CASE_OLD = 'case "github", "host_access", "host_file", "r2_execute", "binutils_query", "file_query":'
CASE_NEW = ('case "github", "host_access", "host_file", "r2_execute", "binutils_query", "file_query",\n'
            '             "hook_compile", "dylib_inject":')


def patch_dispatch_list(ios: pathlib.Path):
    patch(ios / 'Agent' / 'Chat' / 'AIChatViewModel+ConcurrentTools.swift',
          CASE_OLD, CASE_NEW, label='[4] 分发 case 列表')


# ------------------------------------------------ 5. 二进制与模板 dylib

# 02 kfd 与 14 品牌按需求排除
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


def stage_binaries(kit: pathlib.Path, dest: pathlib.Path):
    src_dir = kit / 'shared' / 'bin'
    out_dir = dest / 'ReverseBin'
    out_dir.mkdir(parents=True, exist_ok=True)
    staged = 0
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
    log('暂存 %d/%d 个二进制 → ModKit/ReverseBin/' % (staged, len(BINARIES)))
    return staged


def build_template(kit: pathlib.Path, dest: pathlib.Path):
    engine = kit / 'features' / '04-hook-compiler' / 'src' / 'Engine'
    m_file = engine / 'FuckEngine.m'
    stub = engine / 'FuckEngineStub.m'
    out = dest / 'ReverseBin' / 'FuckEngine.dylib'
    if not m_file.exists() or not stub.exists():
        warn('缺 FuckEngine 源码，跳过模板编译')
        return False
    if shutil.which('xcrun') is None:
        warn('没有 xcrun（非 macOS），跳过模板编译；hook_compile 将报缺模板')
        return False

    try:
        sdk = subprocess.run(['xcrun', '--sdk', 'iphoneos', '--show-sdk-path'],
                             capture_output=True, text=True, check=True).stdout.strip()
    except subprocess.CalledProcessError as exc:
        warn('取 iphoneos SDK 失败：%s' % exc)
        return False

    cmd = [
        'xcrun', '-sdk', 'iphoneos', 'clang',
        '-arch', 'arm64',
        '-miphoneos-version-min=16.0',
        '-dynamiclib', '-fobjc-arc', '-Os',
        '-isysroot', sdk,
        '-framework', 'Foundation',
        '-install_name', '@rpath/FuckEngine.dylib',
        '-o', str(out),
        str(m_file), str(stub),
    ]
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        warn('模板编译失败（不阻断构建）：\n%s' % (result.stderr or '')[-2000:])
        return False

    try:
        out.chmod(0o755)
    except OSError:
        pass

    verify = subprocess.run(
        ['xcrun', '-sdk', 'iphoneos', 'llvm-objdump', '--macho', '-h', str(out)],
        capture_output=True, text=True)
    if '__fuckeng_hk' not in verify.stdout:
        warn('FuckEngine.dylib 里找不到 __fuckeng_hk section')
        return False

    log('编译 FuckEngine.dylib 成功，__fuckeng_hk 已就位')
    return True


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

    log('目标目录 %s' % dest)
    copy_runtime(kit, dest)
    write_locator(dest)
    patch_runtime(dest)
    copy_verbatim(kit, dest)
    patch_integration(dest)
    patch_dispatch_list(ios)
    stage_binaries(kit, dest)
    build_template(kit, dest)

    total = len(list(dest.glob('*.swift')))
    print()
    log('ModKit 目录现有 %d 个 Swift 文件' % total)
    log('工具：hook_compile / dylib_inject；06 抓包 / 08 反检测已逐字编入；12 / 13 二进制在 ReverseBin/')


if __name__ == '__main__':
    main()

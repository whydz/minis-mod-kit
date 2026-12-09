#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""install_reverse_runtime.py — 由 integrate_latest.py 在末尾调用。

构建范围：01 / 04 / 06 / 08 / 09 / 10 / 12 / 13。
排除：02 kfd、14 品牌。

UI 归属（已核实）：
  上游自带 View 的功能：03 / 05 / 06 / 07 / 09 / 15 / 16 / 17
  上游**没有** View 的功能：01 / 04 / 08 / 10 / 12 / 13
    → 这些入口由本脚本生成（ModKitReverseSettingsView / ModKitToolboxView /
      ModKitCloudBackupView / ModKitStealthSettingsView）

01 / 04 使用作者原封源码：
  - features/01/src/DynamicInjector.swift
  - features/04/src/HookKit.swift + Engine/FuckEngine.m(+Stub)
  - core/{ToolError,POSIXRunner,JailbreakRoot}.swift
  原封源码中的 ObjC 依赖由 build/ModKitShim.swift 以纯 Swift 等价实现满足，
  因此无需 Bridging Header、无需改 project.pbxproj。

原则：凡「找不到锚点」一律降级跳过并打日志，绝不因此中断整个构建。
"""

import argparse
import pathlib
import re
import shutil
import subprocess

BINARIES = [
    'opainject', 'ldid',
    'decrypt_helper.dylib', 'AVCodec.dylib',
    'ct_bypass', 'libcrypto.3.dylib', 'libiosexec.1.dylib', 'libxar.1.dylib',
    'insert_dylib', 'optool', 'install_name_tool', 'trollstorehelper',
]

VERBATIM_MODULES = [
    ('06-mitm-proxy', 'src'),
    ('08-stealth-js', 'src'),
    ('09-relay-quota', 'src'),
]

UPSTREAM_VERBATIM = [
    ('01-dynamic-injector', 'src/DynamicInjector.swift'),
    ('04-hook-compiler', 'src/HookKit.swift'),
    ('04-hook-compiler', 'src/Engine/FuckEngine.m'),
    ('04-hook-compiler', 'src/Engine/FuckEngineStub.m'),
]

CORE_FILES = ['ToolError.swift', 'POSIXRunner.swift', 'JailbreakRoot.swift']

IMPORT_RULES = [
    ('Combine', [r'\bObservableObject\b', r'@Published\b', r'\bPassThroughSubject\b',
                 r'\bCurrentValueSubject\b', r'\bAnyCancellable\b']),
    ('Security', [r'\bSecItem\w+', r'\bkSec\w+', r'\bSecCertificate\w*', r'\bSecTrust\w*',
                  r'\bSecKey\w*', r'\bsec_protocol_\w+']),
    ('Network', [r'\bNWListener\b', r'\bNWConnection\b', r'\bNWParameters\b',
                 r'\bNWProtocol\w+', r'\bNWEndpoint\b']),
    ('CryptoKit', [r'\bAES\.GCM\b', r'\bHMAC<', r'\bInsecure\.', r'\bSHA256\.hash\b']),
]


def log(m):
    print('[*] ' + m, flush=True)


def warn(m):
    print('[!] ' + m, flush=True)


def fail(m):
    print('::error::FAIL: ' + m, flush=True)
    print('[x] ' + m, flush=True)
    raise SystemExit(2)


def patch(path, old_anchors, new, label, required=False):
    if isinstance(old_anchors, str):
        old_anchors = [old_anchors]
    if not path.exists():
        if required:
            fail('缺文件 %s' % path)
        warn('%s 跳过：文件不存在 %s' % (label, path.name))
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
        fail('%s 无唯一锚点' % label)
    warn('%s 未命中锚点，跳过（不阻断构建）%s' % (label, path.name))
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


def copy_build_files(kit, dest):
    for name in ('ModKitReverseTools.swift', 'ModKitBundleLocator.swift', 'ModKitShim.swift'):
        src = kit / 'build' / name
        if not src.exists():
            fail('缺 %s' % src)
        (dest / name).write_text(src.read_text(encoding='utf-8'), encoding='utf-8')
        log('拷入 %s' % name)


def copy_upstream_verbatim(kit, dest):
    n = 0
    for module, rel in UPSTREAM_VERBATIM:
        src = kit / 'features' / module / rel
        if not src.exists():
            warn('缺 %s' % src)
            continue
        (dest / ('upstream_' + src.name)).write_text(
            src.read_text(encoding='utf-8'), encoding='utf-8')
        n += 1
        log('原封拷入 %s' % src.name)
    for name in CORE_FILES:
        src = kit / 'core' / name
        if not src.exists():
            warn('缺 core/%s' % name)
            continue
        (dest / ('core_' + name)).write_text(src.read_text(encoding='utf-8'), encoding='utf-8')
        n += 1
        log('原封拷入 core/%s' % name)
    log('01/04 原封源码 + core 共 %d 个文件' % n)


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
    '            let rawHooks = (args["hooks"] as? String) ?? "[]"\n'
    '            let outputName = (args["name"] as? String) ?? "HookPayload"\n'
    '            let hooks = try HookConfigParser.parse(rawHooks)\n'
    '            let url = try HookConfigBuilder.build(hooks: hooks, name: outputName)\n'
    '            return "产物路径：\\(url.path)\\n共 \\(hooks.count) 条 hook（已 ldid 签名）"\n'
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
    '            NavigationLink("抓包代理") { ProxySettingsView() }\n'
    '            NavigationLink("中转站与额度") { RelaySettingsView() }\n'
    '            NavigationLink("反检测脚本") { ModKitStealthSettingsView() }\n'
    '            NavigationLink("注入与 Hook") { ModKitReverseSettingsView() }\n'
    '            NavigationLink("逆向工具箱") { ModKitToolboxView() }\n'
    '            NavigationLink("云备份") { ModKitCloudBackupView() }'
)

SETTINGS_VIEWS = r'''

// MARK: - 08 反检测脚本（上游无 UI，此处补）

@MainActor struct ModKitStealthSettingsView: View {
    @AppStorage("reverse.stealth.enabled") private var enabled = true
    @AppStorage("reverse.stealth.seed") private var seed = 20260101
    var body: some View {
        Form {
            Toggle("启用反检测脚本", isOn: $enabled)
            Stepper(value: $seed, in: 1...99999999) { Text("指纹种子 \(seed)") }
            Section {
                Text("注入到内置浏览器：canvas / WebGL / AudioContext / WebRTC / permissions / chrome 缺失。固定种子使同一站点噪点稳定，避免会话间指纹漂移。")
                    .font(.caption).foregroundStyle(.secondary)
            }
        }.navigationTitle("反检测脚本")
    }
}

// MARK: - 01/04 注入与 Hook（上游无 UI，此处补）

@MainActor struct ModKitReverseSettingsView: View {
    @State private var cap: DynamicInjector.Capability?
    @State private var dylibs: [String] = []
    @State private var status = ""
    @State private var dylibPath = ""
    @State private var bundleID = ""
    @State private var mode = "clean"

    var body: some View {
        Form {
            Section("工具链状态") {
                row("opainject", cap?.hasOpainject ?? false)
                row("ldid", cap?.hasLdid ?? false)
                row("FuckEngine.dylib",
                    FileManager.default.fileExists(atPath: (try? ModKitToolchain.templateURL().path) ?? ""))
                row("越狱根", cap?.jailbreakRoot != nil, detail: cap?.jailbreakRoot)
            }
            Section("已生成 dylib") {
                if dylibs.isEmpty {
                    Text("（空）").foregroundStyle(.secondary)
                } else {
                    ForEach(dylibs, id: \.self) {
                        Text($0).font(.system(.caption, design: .monospaced))
                    }
                }
            }
            Section("手动注入") {
                TextField("dylib 绝对路径", text: $dylibPath)
                    .textInputAutocapitalization(.never).disableAutocorrection(true)
                TextField("目标 bundle id", text: $bundleID)
                    .textInputAutocapitalization(.never).disableAutocorrection(true)
                Picker("模式", selection: $mode) {
                    Text("无痕 clean").tag("clean")
                    Text("普通 standard").tag("standard")
                }
                Button("执行注入") {
                    guard !dylibPath.isEmpty, !bundleID.isEmpty else {
                        status = "请填写 dylib 路径与 bundle id"; return
                    }
                    status = "注入中…"
                    DynamicInjector.inject(dylibPath: dylibPath, bundleID: bundleID,
                                           mode: mode == "standard" ? .standard : .clean) { outcome in
                        status = outcome.message
                    }
                }
            }
            if !status.isEmpty {
                Section("结果") { Text(status).font(.caption).textSelection(.enabled) }
            }
            Section {
                Text("opainject 只能注入自签或 TrollStore 签名的目标；App Store 签名 App 需要内核级授权。")
                    .font(.caption).foregroundStyle(.secondary)
            }
        }
        .navigationTitle("注入与 Hook")
        .onAppear(perform: refresh)
    }

    private func row(_ label: String, _ ok: Bool, detail: String? = nil) -> some View {
        HStack {
            Text(label)
            Spacer()
            Text(ok ? "就绪" : "缺失")
                .foregroundStyle(ok ? Color.green : Color.red)
            if let detail { Text(detail).font(.caption2).foregroundStyle(.secondary) }
        }
    }

    private func refresh() {
        cap = DynamicInjector.probe()
        let dir = "/var/mobile/Documents/DynamicLibraries"
        dylibs = ((try? FileManager.default.contentsOfDirectory(atPath: dir)) ?? [])
            .filter { $0.hasSuffix(".dylib") }.sorted()
    }
}

// MARK: - 12/13 逆向工具箱（上游无 UI，此处补）

@MainActor struct ModKitToolboxView: View {
    private let tools = [
        "insert_dylib", "optool", "install_name_tool",
        "ct_bypass", "trollstorehelper",
        "decrypt_helper.dylib", "AVCodec.dylib"
    ]
    private let recipes: [(String, String)] = [
        ("静态注入 dylib",
         "insert_dylib --strip-codesig --inplace @executable_path/Payload.dylib Target.app/Target"),
        ("optool 加 load command",
         "optool install -c load -p @executable_path/Payload.dylib -t Target.app/Target"),
        ("改 install_name",
         "install_name_tool -change @executable_path/old.dylib @executable_path/new.dylib Binary"),
        ("CoreTrust 绕过",
         "ct_bypass -r Minis.app/Minis")
    ]

    var body: some View {
        Form {
            Section("ReverseBin 工具") {
                ForEach(tools, id: \.self) { t in
                    HStack {
                        Text(t).font(.system(.caption, design: .monospaced))
                        Spacer()
                        Text(ModKitBundleLocator.locate(t) != nil ? "就绪" : "缺失")
                            .font(.caption)
                            .foregroundStyle(ModKitBundleLocator.locate(t) != nil ? Color.green : Color.red)
                    }
                }
            }
            Section("常用命令（点击复制）") {
                ForEach(recipes, id: \.0) { item in
                    VStack(alignment: .leading, spacing: 4) {
                        Text(item.0).font(.caption).foregroundStyle(.secondary)
                        Button {
                            UIPasteboard.general.string = item.1
                        } label: {
                            Text(item.1)
                                .font(.system(.caption2, design: .monospaced))
                                .multilineTextAlignment(.leading)
                        }
                    }
                }
            }
            Section {
                Text("这些工具需在终端里手动执行，路径为 App 包内 ReverseBin/。静态注入修改的是二进制，重装 App 后失效。")
                    .font(.caption).foregroundStyle(.secondary)
            }
        }
        .navigationTitle("逆向工具箱")
    }
}

// MARK: - 10 云备份（上游无 UI 且无源码，此处补：rclone 安装引导 + 常用命令）

@MainActor struct ModKitCloudBackupView: View {
    @State private var status = ""
    private let configPath = "/var/minis/home/.config/rclone/rclone.conf"

    private let recipes: [(String, String)] = [
        ("安装 rclone", "apk add rclone"),
        ("查看版本", "rclone version"),
        ("交互式配置", "rclone config"),
        ("列出远端", "rclone lsd remote:"),
        ("列出文件", "rclone ls remote:path"),
        ("上传目录", "rclone copy /var/minis/workspace remote:minis-backup -P"),
        ("下载目录", "rclone copy remote:minis-backup /var/minis/workspace -P"),
        ("同步（会删远端多余文件）", "rclone sync /var/minis/workspace remote:minis-backup -P"),
        ("挂载为本地目录", "mkdir -p /var/minis/mnt && rclone mount remote: /var/minis/mnt --daemon")
    ]

    var body: some View {
        Form {
            Section("状态") {
                HStack {
                    Text("rclone")
                    Spacer()
                    Text(installed ? "已安装" : "未安装")
                        .foregroundStyle(installed ? Color.green : Color.orange)
                }
                HStack {
                    Text("配置文件")
                    Spacer()
                    Text(FileManager.default.fileExists(atPath: configPath) ? "存在" : "未创建")
                        .foregroundStyle(FileManager.default.fileExists(atPath: configPath)
                                         ? Color.green : Color.secondary)
                }
                Button("重新检测") { refresh() }
            }
            Section("支持的远端") {
                Text("S3 / WebDAV / SFTP / FTP / Azure Blob / OneDrive / Google Drive / Dropbox 等 70+")
                    .font(.caption)
            }
            Section("命令（点击复制到剪贴板）") {
                ForEach(recipes, id: \.0) { item in
                    VStack(alignment: .leading, spacing: 4) {
                        Text(item.0).font(.caption).foregroundStyle(.secondary)
                        Button {
                            UIPasteboard.general.string = item.1
                            status = "已复制：\(item.1)"
                        } label: {
                            Text(item.1)
                                .font(.system(.caption2, design: .monospaced))
                                .multilineTextAlignment(.leading)
                        }
                    }
                }
            }
            if !status.isEmpty {
                Section("提示") { Text(status).font(.caption) }
            }
            Section {
                Text("rclone 运行在 App 内置 Alpine 终端里，不在 iOS 主机上。先把命令复制出来，粘贴到「终端」执行；配置写入 \(configPath)，随 App 数据保留。")
                    .font(.caption).foregroundStyle(.secondary)
            }
        }
        .navigationTitle("云备份")
        .onAppear(perform: refresh)
    }

    /// 主机侧无法直接看到 Alpine 内部，用配置文件存在性 + 常见路径做启发式判断
    private var installed: Bool {
        FileManager.default.fileExists(atPath: configPath)
            || FileManager.default.fileExists(atPath: "/var/minis/home/.config/rclone")
    }

    private func refresh() {
        status = installed ? "检测到 rclone 配置目录" : "尚未检测到 rclone 配置"
    }
}
'''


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
    patch(f, SETTINGS_ANCHOR, SETTINGS_NEW, label='[设置页] 6 个新入口')
    t = f.read_text(encoding='utf-8')
    if 'ModKitCloudBackupView' not in t:
        f.write_text(t + SETTINGS_VIEWS, encoding='utf-8')
        log('[设置页] 反检测/注入Hook/工具箱/云备份 视图 ✓')


NEW_CASE = (
    '        case "hook_compile", "dylib_inject":\n'
    '            do { toolOutput = try await modKitExecute(name: tu.name, args: toolArgs); toolSuccess = true }\n'
    '            catch { toolOutput = String(describing:error); toolSuccess = false }\n'
)


def patch_dispatch_list(ios):
    f = ios / 'Agent' / 'Chat' / 'AIChatViewModel+ConcurrentTools.swift'
    patch(f, ['        case "hook_compile", "dylib_inject", "shell_execute":',
              '        case "shell_execute":'],
          NEW_CASE + '        case "shell_execute":',
          label='[分发列表] hook_compile / dylib_inject')


def patch_persona_label(dest):
    files = sorted(dest.glob('*PersonaViews.swift'))
    if not files:
        warn('[07 UI] 未找到 PersonaViews 副本，跳过')
        return False
    f = files[0]
    t = f.read_text(encoding='utf-8')
    if 'activePersona' in t:
        log('[07 UI] 已处理过')
        return False
    t2 = re.sub(r'    private var armed: Bool \{[^\n]*\}',
                '    private var activePersona: MMKPersona? {\n'
                '        guard store.enabled else { return nil }\n'
                '        return store.personas.first { $0.enabled && !$0.content.isEmpty }\n'
                '    }\n'
                '    private var armed: Bool { activePersona != nil }',
                t, count=1)
    if t2 == t:
        warn('[07 UI] 未匹配 armed 定义，跳过')
        return False
    t3 = t2.replace('"已启用 · 范围待匹配"', '"已启用：\\(activePersona?.name ?? "未命名")"')
    f.write_text(t3, encoding='utf-8')
    log('[07 UI] 显示启用清单名 ✓')
    return True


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
    log('二进制暂存 %d 份' % staged)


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

    copy_build_files(kit, dest)
    copy_upstream_verbatim(kit, dest)
    copy_verbatim(kit, dest)
    patch_integration(dest)
    patch_dispatch_list(ios)
    patch_persona_label(dest)
    stage_binaries(kit, targets)
    build_template(kit, targets)

    print()
    log('ModKit 共 %d 个 Swift 文件' % len(list(dest.glob('*.swift'))))
    log('01/04 原封源码 + ModKitShim（无需桥接头）')
    log('入口：宿主/GitHub/终端/上下文/单会话/逆向分析/目标App/思维/抓包/中转站/反检测/注入Hook/工具箱/云备份')
    log('排除：02 kfd、14 品牌')


if __name__ == '__main__':
    main()

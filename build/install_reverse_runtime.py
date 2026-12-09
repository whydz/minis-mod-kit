#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""install_reverse_runtime.py — 由 integrate_latest.py 在末尾调用。

构建范围：01 / 04 / 06 / 08 / 09 / 10 / 12 / 13。
排除：02 kfd、14 品牌。

入口命名：面向用户，不带实现细节。
UI 风格严格对齐上游 GitHubSettingsView。

01 / 04 使用作者原封源码 + core 依赖；ObjC 依赖由 ModKitShim 以纯 Swift 等价实现满足，
因此无需 Bridging Header、无需改 project.pbxproj。

幂等性：patch() 用独立 marker 判断，不依赖 "new 在 text 里而 old 不在"。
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


def patch(path, old_anchors, new, label, marker=None, required=False):
    """按候选锚点唯一替换。

    marker：幂等判断用的独立特征串（默认取 new 的最后一行非空内容）。
    不能依赖 "new in text and old not in text"——new 通常包含 old，恒为假。
    """
    if isinstance(old_anchors, str):
        old_anchors = [old_anchors]
    if marker is None:
        tail = [ln.strip() for ln in new.strip().splitlines() if ln.strip()]
        marker = tail[-1] if tail else new.strip()

    if not path.exists():
        if required:
            fail('缺文件 %s' % path)
        warn('%s 跳过：文件不存在 %s' % (label, path.name))
        return False

    text = path.read_text(encoding='utf-8')
    if marker in text:
        log('%s 已打过补丁，跳过' % label)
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
    '            NavigationLink("动态注入器") { ModKitInjectorView() }\n'
    '            NavigationLink("Hook 编译器") { ModKitHookView() }\n'
    '            NavigationLink("HTTP/HTTPS 抓包代理") { ProxySettingsView() }\n'
    '            NavigationLink("反检测脚本") { ModKitStealthSettingsView() }\n'
    '            NavigationLink("中转站与额度") { RelaySettingsView() }\n'
    '            NavigationLink("云备份") { ModKitCloudBackupView() }\n'
    '            NavigationLink("脱壳器") { ModKitDecryptorView() }\n'
    '            NavigationLink("自签/注入工具包") { ModKitSideloadView() }'
)

SETTINGS_VIEWS = r'''

// MARK: - 08 反检测脚本

@MainActor struct ModKitStealthSettingsView: View {
    @AppStorage("reverse.stealth.enabled") private var enabled = true
    @AppStorage("reverse.stealth.seed") private var seed = 20260101
    var body: some View {
        Form {
            Section(header: Text("开关")) {
                Toggle("启用反检测脚本", isOn: $enabled)
            }
            Section(header: Text("指纹种子"),
                    footer: Text("固定种子使同一站点在同一设备上的噪点保持稳定，避免会话间指纹漂移。")) {
                Stepper(value: $seed, in: 1...99999999) { Text("种子 \(seed)") }
            }
            Section(header: Text("覆盖范围")) {
                Label("Canvas 指纹噪声", systemImage: "paintbrush")
                Label("WebGL 参数归一化", systemImage: "cube")
                Label("AudioContext 指纹微扰", systemImage: "waveform")
                Label("WebRTC 本地 IP 遮蔽", systemImage: "network")
                Label("CDP 与自动化注入残留", systemImage: "ant")
                Label("permissions 查询一致性", systemImage: "lock.shield")
                Label("chrome 缺失遮蔽", systemImage: "globe")
            }
        }.navigationTitle("反检测脚本")
    }
}

// MARK: - 01 动态注入器

@MainActor struct ModKitInjectorView: View {
    @State private var cap: DynamicInjector.Capability?
    @State private var dylibs: [String] = []
    @State private var dylibPath = ""
    @State private var bundleID = ""
    @State private var mode = "clean"
    @State private var status: String?
    @State private var busy = false

    var body: some View {
        Form {
            Section(header: Text("运行环境")) {
                statusRow("opainject", cap?.hasOpainject ?? false)
                statusRow("ldid", cap?.hasLdid ?? false)
                statusRow("越狱根", cap?.jailbreakRoot != nil, detail: cap?.jailbreakRoot)
            }
            Section(header: Text("已生成 dylib"),
                    footer: Text("目录：/var/mobile/Documents/DynamicLibraries")) {
                if dylibs.isEmpty {
                    Text("暂无").foregroundColor(.secondary)
                } else {
                    ForEach(dylibs, id: \.self) { name in
                        Button(name) {
                            dylibPath = "/var/mobile/Documents/DynamicLibraries/" + name
                        }.font(.system(.caption, design: .monospaced))
                    }
                }
            }
            Section(header: Text("注入目标")) {
                TextField("dylib 绝对路径", text: $dylibPath)
                    .disableAutocorrection(true)
                    .font(.system(.caption, design: .monospaced))
                TextField("目标 bundle id", text: $bundleID)
                    .disableAutocorrection(true)
                Picker("模式", selection: $mode) {
                    Text("无痕 clean").tag("clean")
                    Text("普通 standard").tag("standard")
                }
            }
            Section {
                Button("执行注入") { inject() }
                    .disabled(busy || dylibPath.isEmpty || bundleID.isEmpty)
                if busy { ProgressView() }
                if let status {
                    Text(status).font(.caption).foregroundColor(.secondary).textSelection(.enabled)
                }
            }
            Section(footer: Text("opainject 只能注入自签或 TrollStore 签名的目标；App Store 签名 App 需要内核级授权。")) {
                Label("注入后目标需重启才生效", systemImage: "info.circle")
            }
        }
        .navigationTitle("动态注入器")
        .onAppear(perform: refresh)
    }

    private func statusRow(_ label: String, _ ok: Bool, detail: String? = nil) -> some View {
        HStack {
            Text(label)
            Spacer()
            if let detail { Text(detail).font(.caption).foregroundColor(.secondary) }
            Text(ok ? "就绪" : "缺失").foregroundColor(ok ? .green : .red)
        }
    }

    private func refresh() {
        cap = DynamicInjector.probe()
        let dir = "/var/mobile/Documents/DynamicLibraries"
        dylibs = ((try? FileManager.default.contentsOfDirectory(atPath: dir)) ?? [])
            .filter { $0.hasSuffix(".dylib") }.sorted()
    }

    private func inject() {
        busy = true
        status = "注入中…"
        DynamicInjector.inject(dylibPath: dylibPath, bundleID: bundleID,
                               mode: mode == "standard" ? .standard : .clean) { outcome in
            status = outcome.message
            busy = false
        }
    }
}

// MARK: - 04 Hook 编译器

@MainActor struct ModKitHookView: View {
    @State private var className = ""
    @State private var methodName = ""
    @State private var isClassMethod = false
    @State private var hookType = "logMethod"
    @State private var returnValue = ""
    @State private var outputName = "HookPayload"
    @State private var status: String?
    @State private var busy = false
    @State private var generated: [String] = []

    private let types: [(String, String)] = [
        ("logMethod", "只记录调用"),
        ("returnConstant", "返回固定值"),
        ("blockMethod", "替换实现（返回零值）"),
        ("modifyProperty", "修改属性"),
        ("flexOverride", "FLEX 式覆写"),
        ("methodSwizzle", "方法交换")
    ]

    var body: some View {
        Form {
            Section(header: Text("Hook 目标")) {
                TextField("类名，例如 SpringBoard", text: $className).disableAutocorrection(true)
                TextField("方法名（selector）", text: $methodName).disableAutocorrection(true)
                Toggle("类方法（+）", isOn: $isClassMethod)
            }
            Section(header: Text("Hook 类型")) {
                Picker("类型", selection: $hookType) {
                    ForEach(types, id: \.0) { Text($0.1).tag($0.0) }
                }
                if hookType == "returnConstant" || hookType == "modifyProperty" {
                    TextField("返回值 / 属性值", text: $returnValue).disableAutocorrection(true)
                }
            }
            Section(header: Text("产物"),
                    footer: Text("写入模板 dylib 的 __DATA,__fuckeng_hk 后用 ldid 签名。")) {
                TextField("文件名", text: $outputName).disableAutocorrection(true)
                Button("编译并签名") { compile() }
                    .disabled(busy || className.isEmpty || methodName.isEmpty)
                if busy { ProgressView() }
            }
            if let status {
                Section(header: Text("结果")) {
                    Text(status).font(.caption).textSelection(.enabled)
                }
            }
            Section(header: Text("已生成")) {
                if generated.isEmpty {
                    Text("暂无").foregroundColor(.secondary)
                } else {
                    ForEach(generated, id: \.self) {
                        Text($0).font(.system(.caption, design: .monospaced))
                    }
                }
            }
        }
        .navigationTitle("Hook 编译器")
        .onAppear(perform: refresh)
    }

    private func refresh() {
        let dir = "/var/mobile/Documents/DynamicLibraries"
        generated = ((try? FileManager.default.contentsOfDirectory(atPath: dir)) ?? [])
            .filter { $0.hasSuffix(".dylib") }.sorted()
    }

    private func compile() {
        busy = true
        status = "编译中…"
        var item = "{\"className\":\"\(className)\",\"methodName\":\"\(methodName)\","
        item += "\"isClassMethod\":\(isClassMethod),\"hookType\":\"\(hookType)\""
        if !returnValue.isEmpty { item += ",\"returnValue\":\"\(returnValue)\"" }
        item += "}"
        let json = "[\(item)]"
        do {
            let hooks = try HookConfigParser.parse(json)
            let url = try HookConfigBuilder.build(hooks: hooks, name: outputName)
            status = "产物：\(url.path)\n共 \(hooks.count) 条 hook"
            refresh()
        } catch {
            status = "失败：\(error.localizedDescription)"
        }
        busy = false
    }
}

// MARK: - 12 脱壳器

@MainActor struct ModKitDecryptorView: View {
    var body: some View {
        Form {
            Section(header: Text("组件")) {
                statusRow("decrypt_helper.dylib")
                statusRow("AVCodec.dylib")
            }
            Section(header: Text("使用方式"),
                    footer: Text("需要先用「动态注入器」把 decrypt_helper.dylib 注入目标进程，再在目标内触发 dump。脱壳产物落到 Documents 目录。")) {
                Label("选择 decrypt_helper.dylib 并注入", systemImage: "1.circle")
                Label("启动目标 App 并进入主界面", systemImage: "2.circle")
                Label("注入后在目标内触发 dump", systemImage: "3.circle")
            }
            Section(header: Text("限制")) {
                Label("App Store 签名 App 需要内核级授权，普通环境无法脱壳",
                      systemImage: "exclamationmark.triangle")
            }
        }.navigationTitle("脱壳器")
    }

    private func statusRow(_ name: String) -> some View {
        HStack {
            Text(name).font(.system(.caption, design: .monospaced))
            Spacer()
            let ok = ModKitBundleLocator.locate(name) != nil
            Text(ok ? "就绪" : "缺失").foregroundColor(ok ? .green : .red)
        }
    }
}

// MARK: - 13 自签/注入工具包

@MainActor struct ModKitSideloadView: View {
    private let tools = [
        ("ct_bypass", "CoreTrust 绕过"),
        ("trollstorehelper", "TrollStore 安装辅助"),
        ("insert_dylib", "静态注入 load command"),
        ("optool", "修改 Mach-O load command"),
        ("install_name_tool", "改 install_name"),
        ("ldid", "伪签名")
    ]
    private let recipes: [(String, String)] = [
        ("静态注入 dylib",
         "insert_dylib --strip-codesig --inplace @executable_path/Payload.dylib Target.app/Target"),
        ("optool 添加 load command",
         "optool install -c load -p @executable_path/Payload.dylib -t Target.app/Target"),
        ("修改 install_name",
         "install_name_tool -change @executable_path/old.dylib @executable_path/new.dylib Binary"),
        ("CoreTrust 绕过",
         "ct_bypass -r Minis.app/Minis"),
        ("伪签名可执行文件",
         "ldid -S Binary")
    ]

    var body: some View {
        Form {
            Section(header: Text("工具"), footer: Text("路径：App 包内 ReverseBin/")) {
                ForEach(tools, id: \.0) { item in
                    HStack {
                        VStack(alignment: .leading, spacing: 2) {
                            Text(item.0).font(.system(.caption, design: .monospaced))
                            Text(item.1).font(.caption2).foregroundColor(.secondary)
                        }
                        Spacer()
                        let ok = ModKitBundleLocator.locate(item.0) != nil
                        Text(ok ? "就绪" : "缺失").foregroundColor(ok ? .green : .red)
                    }
                }
            }
            Section(header: Text("常用命令"), footer: Text("点击复制，粘贴到「终端」执行。")) {
                ForEach(recipes, id: \.0) { item in
                    Button {
                        UIPasteboard.general.string = item.1
                    } label: {
                        VStack(alignment: .leading, spacing: 4) {
                            Text(item.0).font(.caption).foregroundColor(.secondary)
                            Text(item.1)
                                .font(.system(.caption2, design: .monospaced))
                                .multilineTextAlignment(.leading)
                        }
                    }
                }
            }
        }.navigationTitle("自签/注入工具包")
    }
}

// MARK: - 10 云备份

@MainActor struct ModKitCloudBackupView: View {
    private let configDir = "/var/minis/home/.config/rclone"
    private let recipes: [(String, String)] = [
        ("安装备份组件", "apk add rclone"),
        ("查看版本", "rclone version"),
        ("交互式配置", "rclone config"),
        ("列出远端", "rclone lsd remote:"),
        ("上传目录", "rclone copy /var/minis/workspace remote:minis-backup -P"),
        ("下载目录", "rclone copy remote:minis-backup /var/minis/workspace -P"),
        ("同步（会删远端多余文件）", "rclone sync /var/minis/workspace remote:minis-backup -P"),
        ("挂载为本地目录", "mkdir -p /var/minis/mnt && rclone mount remote: /var/minis/mnt --daemon")
    ]

    var body: some View {
        Form {
            Section(header: Text("状态"),
                    footer: Text("备份组件运行在 App 内置终端环境里，不在 iOS 主机上。")) {
                HStack {
                    Text("配置目录")
                    Spacer()
                    Text(installed ? "已存在" : "未创建")
                        .foregroundColor(installed ? .green : .secondary)
                }
            }
            Section(header: Text("支持的远端")) {
                Label("S3 / WebDAV / SFTP / FTP", systemImage: "externaldrive.connected.to.line.below")
                Label("Azure Blob / OneDrive / Google Drive / Dropbox", systemImage: "cloud")
                Label("共 70+ 种后端", systemImage: "square.stack.3d.up")
            }
            Section(header: Text("命令"),
                    footer: Text("点击复制，粘贴到「终端」执行。配置写入 \(configDir)，随 App 数据保留。")) {
                ForEach(recipes, id: \.0) { item in
                    Button {
                        UIPasteboard.general.string = item.1
                    } label: {
                        VStack(alignment: .leading, spacing: 4) {
                            Text(item.0).font(.caption).foregroundColor(.secondary)
                            Text(item.1)
                                .font(.system(.caption2, design: .monospaced))
                                .multilineTextAlignment(.leading)
                        }
                    }
                }
            }
        }.navigationTitle("云备份")
    }

    private var installed: Bool {
        FileManager.default.fileExists(atPath: configDir)
    }
}
'''


def patch_integration(dest):
    f = dest / 'ModKitIntegration.swift'
    if not f.exists():
        fail('缺 ModKitIntegration.swift（integrate_latest.py 必须先跑）')
    patch(f, '        return result\n    }\n}',
          TOOL_DEFS + '        return result\n    }\n}',
          label='[工具定义] hook_compile / dylib_inject',
          marker='name:"hook_compile"')
    patch(f, '        if name == "github" {',
          DISPATCH + '        if name == "github" {',
          label='[分发] hook_compile / dylib_inject',
          marker='if name == "hook_compile" {')
    patch(f, SETTINGS_ANCHOR, SETTINGS_NEW,
          label='[设置页] 8 个入口',
          marker='NavigationLink("自签/注入工具包")')
    t = f.read_text(encoding='utf-8')
    if 'ModKitCloudBackupView' not in t:
        f.write_text(t + SETTINGS_VIEWS, encoding='utf-8')
        log('[设置页] 6 个新页面视图 ✓')


NEW_CASE = (
    '        case "hook_compile", "dylib_inject":\n'
    '            do { toolOutput = try await modKitExecute(name: tu.name, args: toolArgs); toolSuccess = true }\n'
    '            catch { toolOutput = String(describing:error); toolSuccess = false }\n'
)


def patch_dispatch_list(ios):
    f = ios / 'Agent' / 'Chat' / 'AIChatViewModel+ConcurrentTools.swift'
    patch(f, '        case "shell_execute":',
          NEW_CASE + '        case "shell_execute":',
          label='[分发列表] hook_compile / dylib_inject',
          marker='case "hook_compile", "dylib_inject":')


# --- 07 思维注入：按当前源码结构（active 版）改文案 ---
# 当前源码关键行：
#   private var active: Persona? { store.personas.first { $0.enabled } }
#   Label("（已激活破甲·\(active.name)）", systemImage: "checkmark.seal.fill")
# 目标：
#   Label("已启用·\(active.name)", ...)
#   并在其后补一行说明「清单同时只启用一份。目标与模型筛选在「编辑」页配置。」
PERSONA_LABEL_OLD = 'Label("（已激活破甲·\\(active.name)）", systemImage: "checkmark.seal.fill")'
PERSONA_LABEL_NEW = (
    'Label("已启用·\\(active.name)", systemImage: "checkmark.seal.fill")\n'
    '                    Text("清单同时只启用一份。目标与模型筛选在「编辑」页配置。")\n'
    '                        .font(.caption).foregroundColor(.secondary)'
)


def patch_persona_label(dest):
    files = sorted(dest.glob('*PersonaViews.swift'))
    if not files:
        warn('[07 UI] 未找到 PersonaViews 副本，跳过')
        return False
    f = files[0]
    t = f.read_text(encoding='utf-8')

    if '已启用·' in t and '目标与模型筛选在「编辑」页配置' in t:
        log('[07 UI] 已处理过')
        return False

    if PERSONA_LABEL_OLD not in t:
        warn('[07 UI] 未找到目标 Label（源码结构可能又变了），跳过')
        return False

    t2 = t.replace(PERSONA_LABEL_OLD, PERSONA_LABEL_NEW, 1)

    # 兼容旧版 armed 结构（如果上游回退）
    if 'private var armed: Bool' in t2 and 'activePersona' not in t2:
        t2 = re.sub(r'    private var armed: Bool \{[^\n]*\}',
                    '    private var activePersona: MMKPersona? {\n'
                    '        guard store.enabled else { return nil }\n'
                    '        return store.personas.first { $0.enabled && !$0.content.isEmpty }\n'
                    '    }\n'
                    '    private var armed: Bool { activePersona != nil }',
                    t2, count=1)

    f.write_text(t2, encoding='utf-8')
    log('[07 UI] Label 改为「已启用·名称」+ 副标题同步 ✓')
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
    log('入口：宿主访问/GitHub/终端/上下文/单会话/逆向分析/目标App/思维注入/'
        '动态注入器/Hook编译器/HTTP-HTTPS抓包代理/反检测脚本/中转站与额度/'
        '云备份/脱壳器/自签-注入工具包')
    log('排除：02 kfd、14 品牌')


if __name__ == '__main__':
    main()

#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""install_reverse_runtime.py — 由 integrate_latest.py 在末尾调用。

构建范围（13 项入口）：
  原有 8 项：03 / 15 / 16 / 17 / 17b / 05 / 目标App / 07（均由上游源码提供）
  新增 5 项：01 动态注入器 / 04 Hook 编译器 / 13 自签工具包 / 09 中转站 / 08 反检测脚本
  排除：02 kfd、06 抓包（HTTPS 半成品）、10 云备份（零源码）、12 脱壳（并入 01）、14 品牌

01 / 04 使用作者原封源码 + core 依赖；ObjC 依赖由 build/ModKitShim.swift 以纯 Swift
等价实现满足，因此无需 Bridging Header、无需改 project.pbxproj。

幂等：patch() 用独立 marker 判断，不依赖 "new 在 text 里而 old 不在"。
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

# 逐字拷贝、不加 MMK 前缀
VERBATIM_MODULES = [
    ('08-stealth-js', 'src'),
    ('09-relay-quota', 'src'),
]

# 作者原封源码（01 / 04）+ core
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
    warn('%s 未命中锚点，跳过（不阻断）%s' % (label, path.name))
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
    log('08/09 共 %d 个文件，其中 %d 个补了 import' % (total, fixed))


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
    '            NavigationLink("自签/注入工具包") { ModKitSideloadView() }\n'
    '            NavigationLink("中转站") { RelaySettingsView() }\n'
    '            NavigationLink("反检测脚本") { ModKitStealthSettingsView() }'
)

SETTINGS_VIEWS = r'''

// MARK: - 反检测脚本

@MainActor struct ModKitStealthSettingsView: View {
    @State private var enabled = StealthJS.isEnabled
    @State private var seed = StealthJS.seed

    var body: some View {
        Form {
            Section(header: Text("总开关")) {
                Toggle("启用反检测", isOn: $enabled)
                    .onChange(of: enabled) { v in StealthJS.isEnabled = v }
            }
            Section(header: Text("指纹种子"),
                    footer: Text("固定种子使同一站点在同一设备上的噪点保持稳定，避免会话间指纹漂移。")) {
                Stepper(value: $seed, in: 1...99999999) {
                    HStack {
                        Text("种子")
                        Spacer()
                        Text("\(seed)").font(.system(.body, design: .monospaced))
                    }
                }
                .onChange(of: seed) { v in StealthJS.seed = v }
            }
            Section(header: Text("覆盖范围")) {
                capability("Canvas 指纹噪声", "paintbrush.fill", .orange)
                capability("WebGL 参数归一化", "cube.fill", .blue)
                capability("AudioContext 指纹微扰", "waveform", .purple)
                capability("WebRTC 本地 IP 遮蔽", "circle.dashed", .green)
                capability("CDP 与自动化注入残留", "xmark.circle", .gray)
                capability("permissions 查询一致性", "lock.shield", .teal)
                capability("chrome 缺失遮蔽", "eye", .pink)
            }
        }.navigationTitle("反检测脚本")
    }

    private func capability(_ title: String, _ symbol: String, _ color: Color) -> some View {
        HStack(spacing: 10) {
            Image(systemName: symbol)
                .font(.system(size: 9))
                .foregroundStyle(.white)
                .frame(width: 21, height: 21)
                .background(color, in: Circle())
            Text(title)
        }
    }
}

// MARK: - 动态注入器

@MainActor struct ModKitInjectorView: View {
    @State private var cap: DynamicInjector.Capability?
    @State private var dylibs: [String] = []
    @State private var dylibPath = ""
    @State private var bundleID = ""
    @State private var mode = "clean"
    @State private var status: String?
    @State private var busy = false

    private let libDir = "/var/mobile/Documents/DynamicLibraries"

    var body: some View {
        Form {
            Section(header: Text("运行环境")) {
                statusRow("opainject", cap?.hasOpainject ?? false)
                statusRow("ldid", cap?.hasLdid ?? false)
                statusRow("越狱根", cap?.jailbreakRoot != nil,
                          detail: cap?.jailbreakRoot)
            }

            Section(header: Text("已生成 dylib"),
                    footer: Text("目录：\(libDir)")) {
                if dylibs.isEmpty {
                    Text("暂无").foregroundStyle(.secondary)
                } else {
                    ForEach(dylibs, id: \.self) { name in
                        Button {
                            dylibPath = libDir + "/" + name
                        } label: {
                            HStack(spacing: 10) {
                                Image(systemName: "doc.fill")
                                    .font(.system(size: 9))
                                    .foregroundStyle(.white)
                                    .frame(width: 21, height: 21)
                                    .background(.gray, in: Circle())
                                Text(name)
                                    .font(.system(.footnote, design: .monospaced))
                                    .foregroundStyle(Color.accentColor)
                                Spacer()
                            }
                        }
                    }
                }
            }

            Section(header: Text("注入目标")) {
                TextField("dylib 绝对路径", text: $dylibPath)
                    .font(.system(.footnote, design: .monospaced))
                    .disableAutocorrection(true)
                    .textInputAutocapitalization(.never)
                TextField("目标 bundle id", text: $bundleID)
                    .disableAutocorrection(true)
                    .textInputAutocapitalization(.never)
                Picker("模式", selection: $mode) {
                    Text("无痕 clean").tag("clean")
                    Text("普通 standard").tag("standard")
                }
            }

            Section {
                Button("执行注入") { inject() }
                    .disabled(busy || dylibPath.isEmpty || bundleID.isEmpty)
                if busy { ProgressView() }
            }

            Section(header: Text("结果")) {
                Text(status ?? "尚未执行")
                    .font(.system(.caption, design: .monospaced))
                    .foregroundStyle(status == nil ? .secondary : .primary)
                    .textSelection(.enabled)
            }

            Section(header: Text("注入限制")) {
                note("opainject 只能注入自签或 TrollStore 签名的目标；App Store 签名 App 需要内核级授权",
                     "exclamationmark.triangle.fill", .orange)
            }

            Section(header: Text("脱壳说明")) {
                note("注入 decrypt_helper.dylib 后在目标内触发 dump，产物落到 Documents 目录",
                     "checkmark.shield.fill", .green)
            }
        }
        .navigationTitle("动态注入器")
        .onAppear(perform: refresh)
    }

    private func statusRow(_ label: String, _ ok: Bool, detail: String? = nil) -> some View {
        HStack(spacing: 10) {
            Image(systemName: ok ? "checkmark.shield.fill" : "shield")
                .font(.system(size: 9))
                .foregroundStyle(.white)
                .frame(width: 21, height: 21)
                .background(ok ? Color.green : Color.gray, in: Circle())
            Text(label)
            Spacer()
            if let detail {
                Text(detail)
                    .font(.system(.caption, design: .monospaced))
                    .foregroundStyle(.secondary)
            }
            if ok {
                HStack(spacing: 4) {
                    Image(systemName: "checkmark.circle.fill")
                        .font(.system(size: 12))
                    Text("就绪").font(.system(size: 15))
                }.foregroundStyle(.green)
            } else {
                Text("缺失").font(.system(size: 15)).foregroundStyle(.red)
            }
        }
    }

    private func note(_ text: String, _ symbol: String, _ color: Color) -> some View {
        HStack(alignment: .top, spacing: 10) {
            Image(systemName: symbol)
                .font(.system(size: 9))
                .foregroundStyle(.white)
                .frame(width: 21, height: 21)
                .background(color, in: Circle())
            Text(text).font(.system(size: 15)).fixedSize(horizontal: false, vertical: true)
        }
    }

    private func refresh() {
        cap = DynamicInjector.probe()
        dylibs = ((try? FileManager.default.contentsOfDirectory(atPath: libDir)) ?? [])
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

// MARK: - Hook 编译器

@MainActor struct ModKitHookView: View {
    @State private var className = ""
    @State private var methodName = ""
    @State private var isClassMethod = false
    @State private var hookType: HookType = .logMethod
    @State private var returnValue = ""
    @State private var outputName = "HookPayload"
    @State private var status: String?
    @State private var busy = false
    @State private var generated: [String] = []

    private let libDir = "/var/mobile/Documents/DynamicLibraries"

    var body: some View {
        Form {
            Section(header: Text("Hook 目标")) {
                TextField("类名，例如 SpringBoard", text: $className)
                    .disableAutocorrection(true)
                    .textInputAutocapitalization(.never)
                TextField("方法名（selector）", text: $methodName)
                    .disableAutocorrection(true)
                    .textInputAutocapitalization(.never)
                Toggle("类方法（+）", isOn: $isClassMethod)
            }

            Section(header: Text("Hook 类型"),
                    footer: Text("可选：返回固定值 / 替换实现 / 修改属性 / FLEX 覆写 / 方法交换。")) {
                Picker("类型", selection: $hookType) {
                    ForEach(HookType.allCases, id: \.self) { t in
                        Text(t.title).tag(t)
                    }
                }
                if hookType == .returnConstant || hookType == .modifyProperty {
                    TextField("返回值 / 属性值", text: $returnValue)
                        .disableAutocorrection(true)
                }
            }

            Section(header: Text("产物"),
                    footer: Text("写入模板 dylib 的 __DATA,__fuckeng_hk section 后，用 ldid 签名。")) {
                TextField("文件名", text: $outputName).disableAutocorrection(true)
                Button("编译并签名") { compile() }
                    .disabled(busy || className.isEmpty || methodName.isEmpty)
                if busy { ProgressView() }
            }

            Section(header: Text("结果")) {
                Text(status ?? "尚未编译")
                    .font(.system(.caption, design: .monospaced))
                    .foregroundStyle(status == nil ? .secondary : .primary)
                    .textSelection(.enabled)
            }

            Section(header: Text("已生成")) {
                if generated.isEmpty {
                    Text("暂无").foregroundStyle(.secondary)
                } else {
                    ForEach(generated, id: \.self) { name in
                        HStack(spacing: 10) {
                            Image(systemName: "doc.fill")
                                .font(.system(size: 9))
                                .foregroundStyle(.white)
                                .frame(width: 21, height: 21)
                                .background(.gray, in: Circle())
                            Text(name).font(.system(.footnote, design: .monospaced))
                        }
                    }
                }
            }
        }
        .navigationTitle("Hook 编译器")
        .onAppear(perform: refresh)
    }

    private func refresh() {
        generated = ((try? FileManager.default.contentsOfDirectory(atPath: libDir)) ?? [])
            .filter { $0.hasSuffix(".dylib") }.sorted()
    }

    private func compile() {
        busy = true
        status = "编译中…"
        let spec = HookSpec(className: className,
                            methodName: methodName,
                            isClassMethod: isClassMethod,
                            hookType: hookType,
                            returnValue: returnValue.isEmpty ? nil : returnValue)
        do {
            let url = try HookConfigBuilder.build(hooks: [spec], name: outputName)
            status = "产物：\(url.path)"
            refresh()
        } catch {
            status = "失败：\(error.localizedDescription)"
        }
        busy = false
    }
}

// MARK: - 自签/注入工具包

@MainActor struct ModKitSideloadView: View {
    private let tools: [(String, String, String, Color)] = [
        ("ct_bypass", "CoreTrust 绕过", "checkmark.shield.fill", .red),
        ("trollstorehelper", "TrollStore 安装辅助", "shippingbox.fill", .orange),
        ("insert_dylib", "静态注入 load command", "arrow.right.circle.fill", .purple),
        ("optool", "修改 Mach-O load command", "wrench.adjustable.fill", .indigo),
        ("install_name_tool", "改 install_name", "slider.horizontal.3", .teal),
        ("ldid", "伪签名", "signature", .green),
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
         "ldid -S Binary"),
    ]

    var body: some View {
        Form {
            Section(header: Text("工具"), footer: Text("路径：App 包内 ReverseBin/")) {
                ForEach(tools, id: \.0) { item in
                    let ok = ModKitBundleLocator.locate(item.0) != nil
                    HStack(spacing: 10) {
                        Image(systemName: item.2)
                            .font(.system(size: 9))
                            .foregroundStyle(.white)
                            .frame(width: 21, height: 21)
                            .background(item.3, in: Circle())
                        VStack(alignment: .leading, spacing: 1) {
                            Text(item.0).font(.system(.footnote, design: .monospaced))
                            Text(item.1).font(.caption2).foregroundStyle(.secondary)
                        }
                        Spacer()
                        if ok {
                            HStack(spacing: 4) {
                                Image(systemName: "checkmark.circle.fill").font(.system(size: 12))
                                Text("就绪").font(.system(size: 15))
                            }.foregroundStyle(.green)
                        } else {
                            Text("缺失").font(.system(size: 15)).foregroundStyle(.red)
                        }
                    }
                }
            }

            Section(header: Text("常用命令"), footer: Text("点击复制，粘贴到「终端」执行。")) {
                ForEach(recipes, id: \.0) { item in
                    Button {
                        UIPasteboard.general.string = item.1
                    } label: {
                        VStack(alignment: .leading, spacing: 3) {
                            Text(item.0).font(.caption).foregroundStyle(.secondary)
                            Text(item.1)
                                .font(.system(.caption2, design: .monospaced))
                                .multilineTextAlignment(.leading)
                        }
                    }
                }
            }
        }
        .navigationTitle("自签/注入工具包")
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
          label='[设置页] 5 个新入口',
          marker='NavigationLink("反检测脚本")')
    t = f.read_text(encoding='utf-8')
    if 'ModKitSideloadView' not in t:
        f.write_text(t + SETTINGS_VIEWS, encoding='utf-8')
        log('[设置页] 3 个新页面视图 ✓')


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


PERSONA_ARMED_OLD = ('    private var armed: Bool { store.enabled && '
                     'store.personas.contains { $0.enabled && !$0.content.isEmpty } }')

PERSONA_ARMED_NEW = (
    '    private var activePersona: MMKPersona? {\n'
    '        guard store.enabled else { return nil }\n'
    '        return store.personas.first { $0.enabled && !$0.content.isEmpty }\n'
    '    }\n'
    '    private var armed: Bool { activePersona != nil }'
)


def patch_persona_label(dest):
    """三处同步：armed 计算属性、Label 文案、Section 副标题。"""
    files = sorted(dest.glob('*PersonaViews.swift'))
    if not files:
        warn('[07 UI] 未找到 PersonaViews 副本，跳过')
        return False
    f = files[0]
    t = f.read_text(encoding='utf-8')
    if 'activePersona' in t:
        log('[07 UI] 已处理过')
        return False

    if PERSONA_ARMED_OLD not in t:
        warn('[07 UI] 未匹配 armed 定义，跳过')
        return False
    t2 = t.replace(PERSONA_ARMED_OLD, PERSONA_ARMED_NEW, 1)

    t3 = t2.replace('"已启用 · 范围待匹配"',
                    '"已启用·\\(activePersona?.name ?? "未命名")"')
    if t3 == t2:
        warn('[07 UI] 未匹配 Label 文案，跳过')
        return False

    t4 = t3.replace(
        '"清单同时只启用一份。是否实际匹配还取决于正文、目标和模型筛选。"',
        '"清单同时只启用一份。目标与模型筛选在「编辑」页配置。"')
    if t4 == t3:
        warn('[07 UI] 未匹配 Section 副标题（不影响功能）')

    f.write_text(t4, encoding='utf-8')
    log('[07 UI] armed + Label + 副标题 三处同步 ✓')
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
    log('入口 13 项：宿主/GitHub/终端/上下文/单会话/逆向分析/目标App/思维注入'
        ' + 动态注入器/Hook编译器/自签工具包/中转站/反检测脚本')
    log('排除：02 kfd、06 抓包、10 云备份、12 脱壳（并入 01）、14 品牌')


if __name__ == '__main__':
    main()

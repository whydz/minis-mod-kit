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
                    Text("标准 standard").tag("standard")
                }
                Button("执行注入") { inject() }
                    .disabled(busy || dylibPath.isEmpty || bundleID.isEmpty)
                if busy { ProgressView() }
            }

            Section(header: Text("结果")) {
                Text(status ?? "尚未注入")
                    .font(.system(.caption, design: .monospaced))
                    .foregroundStyle(status == nil ? .secondary : .primary)
                    .textSelection(.enabled)
            }

            Section(header: Text("注入限制")) {
                note("opainject 只能注入自签或 TrollStore 签名的目标；App Store 签名 App 需要内核级授权", "exclamationmark.triangle.fill", .orange)
            }

            Section(header: Text("脱壳说明")) {
                note("注入 decrypt_helper.dylib 后在目标内触发 dump，产物落到 Documents 目录", "checkmark.shield.fill", .green)
            }
        }
        .navigationTitle("动态注入器")
        .onAppear {
            cap = DynamicInjector.probe()
            refresh()
        }
    }

    private func statusRow(_ title: String, _ ok: Bool, detail: String? = nil) -> some View {
        HStack(spacing: 10) {
            Image(systemName: ok ? "checkmark.circle.fill" : "xmark.circle.fill")
                .font(.system(size: 12))
                .foregroundStyle(ok ? .green : .red)
            Text(title)
            Spacer()
            if let d = detail, !d.isEmpty {
                Text(d).font(.system(.caption, design: .monospaced)).foregroundStyle(.secondary)
            } else {
                Text(ok ? "就绪" : "缺失").font(.system(size: 15)).foregroundStyle(ok ? .green : .red)
            }
        }
    }

    private func note(_ text: String, _ symbol: String, _ color: Color) -> some View {
        HStack(spacing: 10) {
            Image(systemName: symbol)
                .font(.system(size: 9))
                .foregroundStyle(.white)
                .frame(width: 21, height: 21)
                .background(color, in: Circle())
            Text(text).font(.caption).foregroundStyle(.secondary)
        }
    }

    private func refresh() {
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
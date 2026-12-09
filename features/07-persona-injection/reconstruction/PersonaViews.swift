import SwiftUI
import UniformTypeIdentifiers

@available(iOS 16.0, macOS 13.0, *)
@MainActor public struct PersonaSettingsView: View {
    @ObservedObject private var store: PersonaStore
    @State private var editor: PersonaDraftSheet?
    @State private var preview: PersonaPreviewSheet?
    @State private var notice: PersonaNotice?
    @State private var importing = false
    @State private var exporting = false
    @State private var exportDocument: PersonaJSONDocument?
    @State private var status: String?
    public init(store: PersonaStore) { _store = ObservedObject(wrappedValue: store) }
    private var selected: Int { store.personas.filter(\.enabled).count }
    private var armed: Bool { store.enabled && store.personas.contains { $0.enabled && !$0.content.isEmpty } }

    public var body: some View {
        NavigationStack {
            Form {
                Section("总开关") {
                    Toggle("启用思维注入", isOn: Binding(get: { store.enabled }, set: { v in perform("保存开关失败") { try store.setEnabled(v) } }))
                    Label(armed ? "已启用 · 范围待匹配" : "未生效", systemImage: armed ? "checkmark.shield.fill" : "shield")
                        .foregroundStyle(armed ? Color.green : Color.secondary)
                    Text("清单同时只启用一份。是否实际匹配还取决于正文、目标和模型筛选。")
                        .font(.caption).foregroundStyle(.secondary)
                }
                if let error = store.loadError {
                    Section("配置读取错误") { Text(error).font(.caption).foregroundStyle(.red).textSelection(.enabled) }
                }
                Section("思维清单 · \(selected) / \(store.personas.count)") {
                    if store.personas.isEmpty { Text("暂无条目，可新建、导入 JSON 或恢复模板。").foregroundStyle(.secondary) }
                    ForEach(store.personas) { p in row(p) }
                }
                Section {
                    Button("预览当前完整 system") { preview = PersonaPreviewSheet(draft: nil) }
                    Button("导入 JSON") { importing = true }
                    Button("导出 JSON") { do { exportDocument = PersonaJSONDocument(data: try store.exportJSON()); exporting = true } catch { show("导出失败", error) } }
                    Button("新增思维") { editor = PersonaDraftSheet(persona: Persona(name: "新思维", content: "")) }
                    Button("恢复五个内置模板", role: .destructive) { notice = PersonaNotice(title: "恢复内置模板？", message: "用户条目会保留；同 ID 的内置条目将恢复默认值。", action: .reset) }
                    if let status { Text(status).font(.caption).foregroundStyle(.secondary) }
                } header: { Text("预览与配置") } footer: {
                    Text("自检口令在本机直接回执，不发送请求。该回执只检查本地链路，不能证明模型已收到或遵循system注入。")
                }
            }
            .navigationTitle("破甲（思维注入）")
            .toolbar { ToolbarItem(placement: .primaryAction) { Button { editor = PersonaDraftSheet(persona: Persona(name: "新思维", content: "")) } label: { Image(systemName: "plus") } } }
        }
        .sheet(item: $editor) { item in PersonaEditorSheet(store: store, initial: item.persona, save: save) }
        .sheet(item: $preview) { item in PersonaPreviewSheetView(store: store, draft: item.draft) }
        .alert(item: $notice) { item in
            if item.action == .reset {
                Alert(title: Text(item.title), message: Text(item.message), primaryButton: .destructive(Text("恢复")) { perform("恢复内置模板失败") { try store.resetBuiltins() } }, secondaryButton: .cancel())
            } else if case .delete(let id) = item.action {
                Alert(title: Text(item.title), message: Text(item.message), primaryButton: .destructive(Text("删除")) { perform("删除失败") { try store.remove(id) } }, secondaryButton: .cancel())
            } else {
                Alert(title: Text(item.title), message: Text(item.message), dismissButton: .default(Text("好")))
            }
        }
        .fileImporter(isPresented: $importing, allowedContentTypes: [.json], allowsMultipleSelection: false) { result in
            perform("导入失败") {
                let urls = try result.get()
                guard let url = urls.first else { throw CocoaError(.fileNoSuchFile) }
                let scoped = url.startAccessingSecurityScopedResource(); defer { if scoped { url.stopAccessingSecurityScopedResource() } }
                try store.importJSON(Data(contentsOf: url)); status = "已导入 \(store.personas.count) 条。"
            }
        }
        .fileExporter(isPresented: $exporting, document: exportDocument, contentType: .json, defaultFilename: "Personas") { result in
            switch result { case .success: status = "JSON 导出完成。"; case .failure(let e): show("导出失败", e) }
        }
    }
    @ViewBuilder private func row(_ p: Persona) -> some View {
        VStack(alignment: .leading, spacing: 7) {
            HStack {
                Image(systemName: p.enabled ? "checkmark.circle.fill" : "circle").foregroundStyle(p.enabled ? Color.accentColor : Color.secondary)
                VStack(alignment: .leading) {
                    HStack { Text(p.name).font(.headline); if p.builtin { Text("内置").font(.caption).foregroundStyle(.secondary) } }
                    if !p.desc.isEmpty { Text(p.desc).font(.caption).foregroundStyle(.secondary).lineLimit(2) }
                    Text("\(modeName(p.mode)) · \(p.content.utf8.count) bytes · target \(p.targets.count) / model \(p.models.count)").font(.caption2).foregroundStyle(.secondary)
                }
                Spacer()
                Button(p.enabled ? (selected > 1 ? "仅启用此项" : "停用") : "启用") {
                    perform("切换失败") { if p.enabled && selected == 1 { try store.setEnabled(false, for: p.id) } else { try store.activateOnly(p.id) } }
                }.buttonStyle(.borderless)
            }
            HStack {
                Button("编辑") { editor = PersonaDraftSheet(persona: p) }
                Button("预览") { preview = PersonaPreviewSheet(draft: p) }
                Button("复制") { var copy = p; copy.id = UUID().uuidString; copy.name += "（副本）"; copy.builtin = false; copy.enabled = false; editor = PersonaDraftSheet(persona: copy) }
                Button("删除", role: .destructive) { notice = PersonaNotice(title: "删除条目？", message: p.name, action: .delete(p.id)) }
            }.buttonStyle(.borderless).font(.caption)
        }.padding(.vertical, 5)
    }
    private func modeName(_ m: PersonaMode) -> String { switch m { case .prepend: return "前置"; case .append: return "后置"; case .replace: return "替换" } }
    private func save(_ p: Persona) throws { try store.upsert(p); status = "已保存：\(p.name)" }
    private func perform(_ title: String, _ action: () throws -> Void) { do { try action() } catch { show(title, error) } }
    private func show(_ title: String, _ error: Error) { notice = PersonaNotice(title: title, message: String(describing: error)) }
}

@available(iOS 16.0, macOS 13.0, *)
@MainActor private struct PersonaEditorSheet: View {
    @Environment(\.dismiss) private var dismiss
    let store: PersonaStore
    let save: (Persona) throws -> Void
    @State private var value: Persona
    @State private var targetText: String
    @State private var modelText: String
    @State private var preview: PersonaDraftSheet?
    @State private var error: String?
    init(store: PersonaStore, initial: Persona, save: @escaping (Persona) throws -> Void) {
        self.store = store; self.save = save; _value = State(initialValue: initial)
        _targetText = State(initialValue: initial.targets.joined(separator: "\n")); _modelText = State(initialValue: initial.models.joined(separator: "\n"))
    }
    var body: some View {
        NavigationStack {
            Form {
                Section("基本信息") {
                    TextField("名称", text: $value.name)
                    TextField("说明", text: $value.desc, axis: .vertical).lineLimit(2...5)
                    HStack { Text("ID"); Spacer(); Text(value.id).font(.caption).textSelection(.enabled) }
                    HStack { Text("内置标记（只读）"); Spacer(); Text(value.builtin ? "是" : "否") }
                    Toggle("启用此思维", isOn: $value.enabled)
                }
                Section("正文与注入位置") {
                    Picker("模式", selection: $value.mode) { ForEach(PersonaMode.allCases) { m in Text(modeName(m)).tag(m) } }
                    TextEditor(text: $value.content).font(.system(.body, design: .monospaced)).frame(minHeight: 220)
                    Text("正文 \(value.content.utf8.count) UTF-8 bytes；空正文不参与注入。")
                        .font(.caption).foregroundStyle(.secondary)
                }
                Section("回复与本地自检") {
                    TextField("回复前缀（可选）", text: optional(\.replyPrefix))
                    TextField("自检口令（可选）", text: optional(\.selfcheckPass))
                    TextField("本地回执（可选）", text: optional(\.selfcheckReply), axis: .vertical).lineLimit(2...5)
                    Text("口令在本机直接回执，不请求模型。它不能证明模型收到或遵循注入。")
                        .font(.caption).foregroundStyle(.secondary)
                }
                Section("目标与模型筛选") {
                    TextField("Target，每行或逗号一项", text: $targetText, axis: .vertical).lineLimit(3...8)
                    TextField("Model，每行或逗号一项", text: $modelText, axis: .vertical).lineLimit(3...8)
                    Text("空列表不限制。Target 匹配 provider/model entry 标识，Model 匹配模型 ID。")
                        .font(.caption).foregroundStyle(.secondary)
                }
                Section("预览") { Button("预览未保存内容") { preview = PersonaDraftSheet(persona: prepared) } }
                if let error { Section("保存失败") { Text(error).foregroundStyle(.red).textSelection(.enabled) } }
            }
            .navigationTitle("编辑思维")
            .toolbar {
                ToolbarItem(placement: .cancellationAction) { Button("取消") { dismiss() } }
                ToolbarItem(placement: .confirmationAction) { Button("保存") { do { try save(prepared); dismiss() } catch { self.error = String(describing: error) } }.disabled(value.name.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty) }
            }
        }
        .sheet(item: $preview) { item in PersonaPreviewSheetView(store: store, draft: item.persona) }
    }
    private var prepared: Persona { var p=value;p.targets=parseFilter(targetText);p.models=parseFilter(modelText);return p }
    private func optional(_ key: WritableKeyPath<Persona,String?>)->Binding<String>{Binding(get:{value[keyPath:key] ?? ""},set:{value[keyPath:key]=$0.isEmpty ? nil : $0})}
    private func modeName(_ m:PersonaMode)->String{switch m{case .prepend:return "前置（保留原 system）";case .append:return "后置（保留原 system）";case .replace:return "替换原 system"}}
}

@available(iOS 16.0, macOS 13.0, *)
@MainActor private struct PersonaPreviewSheetView: View {
    let store:PersonaStore;let draft:Persona?
    @State private var system="";@State private var target="";@State private var model="";@State private var check=""
    var body:some View{NavigationStack{Form{
        Section("预览输入"){
            TextEditor(text:$system).font(.system(.body,design:.monospaced)).frame(minHeight:120)
            TextField("Target 实际值",text:$target);TextField("Model ID",text:$model)
            Text("Target 来自当前会话的 provider entry / model 标识。") .font(.caption).foregroundStyle(.secondary)
        }
        Section("完整 system 输出"){
            HStack{Text("匹配 activeCount");Spacer();Text("\(result.activeCount)")}
            HStack{Text("UTF-8 字节");Spacer();Text("\(result.bytes)")}
            ScrollView{Text(result.text.isEmpty ? "（空）":result.text).font(.system(.body,design:.monospaced)).frame(maxWidth:.infinity,alignment:.leading).textSelection(.enabled)}.frame(minHeight:240,maxHeight:480)
        }
        Section("固定尾注（只读）"){Text(PersonaEngine.defaultTail).font(.system(.body,design:.monospaced)).textSelection(.enabled)}
        Section("本地自检（不会请求模型）"){
            TextField("口令",text:$check)
            if !check.isEmpty { Text(receipt ?? "没有匹配本地口令。") }
            Text("本地字段命中仅验证客户端回执链路，不代表远端模型接受 system 提示。").font(.caption).foregroundStyle(.secondary)
        }
    }.navigationTitle("思维注入预览")}}
    private var entries:[Persona]{guard let draft else{return store.personas};var p=store.personas;if let i=p.firstIndex(where:{$0.id==draft.id}){p[i]=draft}else{p.append(draft)};if draft.enabled{for i in p.indices where p[i].id != draft.id{p[i].enabled=false}};return p}
    private var result:(text:String,activeCount:Int,bytes:Int){guard store.enabled else{return(system,0,system.utf8.count)};return PersonaEngine.preview(system:system,personas:entries,target:target.isEmpty ? nil:target,model:model.isEmpty ? nil:model)}
    private var receipt:String?{guard store.enabled else{return nil};return PersonaEngine.localReceipt(input:check,personas:PersonaEngine.active(entries,target:target.isEmpty ? nil:target,model:model.isEmpty ? nil:model))}
}

@available(iOS 16.0, macOS 13.0, *)
private struct PersonaJSONDocument:FileDocument{
    static var readableContentTypes:[UTType]{[.json]};var data:Data
    init(data:Data){self.data=data}
    init(configuration:ReadConfiguration)throws{guard let d=configuration.file.regularFileContents else{throw CocoaError(.fileReadCorruptFile)};data=d}
    func fileWrapper(configuration:WriteConfiguration)throws->FileWrapper{FileWrapper(regularFileWithContents:data)}
}
@available(iOS 16.0, macOS 13.0, *)
private struct PersonaDraftSheet:Identifiable{let id=UUID();let persona:Persona}
@available(iOS 16.0, macOS 13.0, *)
private struct PersonaPreviewSheet:Identifiable{let id=UUID();let draft:Persona?}
@available(iOS 16.0, macOS 13.0, *)
private struct PersonaNotice:Identifiable{
    enum Action:Equatable{case none,reset,delete(String)}
    let id=UUID();let title:String;let message:String;let action:Action
    init(title:String,message:String,action:Action = .none){self.title=title;self.message=message;self.action=action}
}
private func parseFilter(_ s:String)->[String]{var seen=Set<String>();return s.components(separatedBy:CharacterSet.newlines.union(CharacterSet(charactersIn:",，"))).map{$0.trimmingCharacters(in:.whitespacesAndNewlines)}.filter{!$0.isEmpty && seen.insert($0).inserted}}

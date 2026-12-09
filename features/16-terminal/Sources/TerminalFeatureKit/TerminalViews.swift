import SwiftUI

@MainActor public struct TerminalSettingsView: View {
    @ObservedObject private var settings: TerminalSettings
    public init(settings: TerminalSettings) { self.settings = settings }
    public var body: some View {
        Form {
            Section(header: Text("AI 终端调用")) { Toggle("允许 AI 调用终端", isOn: $settings.allowAIShell) }
            Section(header: Text("权限档位")) {
                Picker("执行身份", selection: $settings.privilege) { ForEach(TerminalPrivilege.allCases) { Text($0.label).tag($0) } }
                Text("iSH Root 是 Alpine 模拟环境身份。系统 Root 需要接入方提供已具备能力的执行后端。").font(.caption)
            }
            Section(header: Text("执行设置")) {
                TextField("工作目录", text: $settings.workingDirectory).disableAutocorrection(true)
                Stepper("输出上限：\(settings.maxOutputLines) 行", value: $settings.maxOutputLines, in: 100...100000, step: 100)
            }
        }.navigationTitle("终端")
    }
}
@MainActor public struct TerminalStreamView: View {
    @ObservedObject private var coordinator: TerminalCoordinator
    @State private var input = ""
    @State private var error: String?
    public init(coordinator: TerminalCoordinator) { self.coordinator = coordinator }
    public var body: some View {
        VStack {
            // Basic stream inspector. Replace with an ANSI/VT renderer for full screen apps.
            ScrollView { Text(String(decoding: coordinator.output, as: UTF8.self)).font(.system(.caption, design: .monospaced)).frame(maxWidth: .infinity, alignment: .leading).textSelection(.enabled) }
            HStack {
                TextField("命令或输入", text: $input).disableAutocorrection(true)
                Button("发送") { perform { try coordinator.send(Data((input + "\n").utf8)); input = "" } }
                Button("Ctrl-C") { perform { try coordinator.interrupt() } }
            }
            HStack {
                Button("启动") { Task { do { try await coordinator.start() } catch { self.error = String(describing: error) } } }
                Button("停止") { perform { try coordinator.stop() } }
                Button("清屏") { coordinator.clear() }
            }
            if let error { Text(error).foregroundColor(.red) }
        }.padding().navigationTitle("终端输出")
    }
    private func perform(_ action: () throws -> Void) { do { try action() } catch { self.error = String(describing: error) } }
}

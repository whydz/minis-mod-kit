import SwiftUI

@MainActor public struct AnalysisSettingsView: View {
    @ObservedObject private var settings: AnalysisSettings
    public init(settings: AnalysisSettings) { self.settings = settings }
    public var body: some View {
        Form {
            Section(header: Text("深度分析引擎")) {
                Toggle("radare2 / r2ghidra", isOn: $settings.deepAnalysis)
                Text("r2ghidra 是 r2 插件，工具后端需要预装并能加载它。").font(.caption)
            }
            Section(header: Text("辅助工具")) {
                Toggle("Capstone 指令引擎", isOn: $settings.capstone)
                Toggle("binutils 工具集", isOn: $settings.binutils)
                Toggle("文件与数据库识别", isOn: $settings.fileTools)
            }
            Text("本组件提供调用接口；实际工具和执行环境由宿主工程提供。").font(.caption)
        }.navigationTitle("逆向分析")
    }
}
@MainActor public struct TargetAppsView: View {
    private let catalog: InstalledAppCatalog
    private let delivery: BinaryDelivery
    @State private var apps: [InstalledAppInfo] = []
    @State private var query = ""
    @State private var includeSystem = false
    @State private var status = ""
    public init(catalog: InstalledAppCatalog, delivery: BinaryDelivery) { self.catalog = catalog; self.delivery = delivery }
    public var body: some View {
        List {
            Toggle("包含系统 App", isOn: $includeSystem)
            Button("刷新") { reload() }
            ForEach(apps.filter { query.isEmpty || $0.name.localizedCaseInsensitiveContains(query) || $0.bundleID.localizedCaseInsensitiveContains(query) }) { app in
                VStack(alignment: .leading) {
                    Text(app.name)
                    Text(app.bundleID).font(.caption)
                    Text(app.bundleURL.path).font(.caption2)
                    Button("复制主二进制到工作区") {
                        do {
                            guard let binary = app.executableURL else { throw ReverseAnalysisError.invalidArgument }
                            let info = try? BinaryInspector.inspect(binary)
                            let encrypted = info?.contains(where: { $0.encrypted }) == true
                            status = try delivery.copy(binary).path + (encrypted ? "（磁盘文件仍有加密切片）" : "")
                        } catch { status = String(describing: error) }
                    }
                }
            }
            if !status.isEmpty { Text(status).font(.caption) }
        }.searchable(text: $query).navigationTitle("目标 App 管理").onAppear(perform: reload)
    }
    private func reload() {
        do { apps = try catalog.list(includeSystem: includeSystem); status = "读取到 \(apps.count) 个 App" }
        catch { status = String(describing: error) }
    }
}

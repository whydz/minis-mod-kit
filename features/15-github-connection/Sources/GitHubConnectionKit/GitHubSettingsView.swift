import SwiftUI

@MainActor public struct GitHubSettingsView: View {
    @ObservedObject private var service: GitHubService
    @State private var token = ""
    @State private var editing = false
    @State private var busy = false
    @State private var error: String?

    public init(service: GitHubService) { self.service = service }

    /// 与 `SettingsSheet` 内圆形图标完全同规格：9pt 白色符号，21×21 圆形底。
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

    private func verify() {
        guard !busy else { return }
        busy = true; error = nil
        Task {
            defer { busy = false }
            do { try await service.verifyAndLoad() } catch { self.error = String(describing: error) }
        }
    }

    public var body: some View {
        Form {
            if let account = service.account {
                Section(header: Text("当前账号")) {
                    Text(account.name ?? account.login)
                    Text("@" + account.login)
                    Text("公开仓库：\(account.publicRepos)；私有仓库：\(account.privateRepos ?? 0)")
                    Text(account.scopes ?? "服务器未返回权限列表（fine-grained token 可能不提供此头）")
                        .font(.caption)
                    Text(service.connected ? "已验证连接" : "已缓存账号，尚未验证")
                }
            }

            Section(header: Text("个人访问令牌"),
                    footer: Text("令牌保存在系统 Keychain 中。API 操作以此令牌所属账号执行。")) {
                if editing || service.account == nil {
                    SecureField("GitHub personal access token", text: $token)
                        .disableAutocorrection(true)
                    Button("保存并验证") {
                        do { try service.setToken(token); token = ""; editing = false; verify() }
                        catch { self.error = String(describing: error) }
                    }
                    .disabled(token.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty || busy)
                }
                Button("重新验证连接", action: verify).disabled(busy)
                Button("更换令牌") { editing = true }
                Button("断开连接", role: .destructive) {
                    do { try service.disconnect(); token = ""; editing = false }
                    catch { self.error = String(describing: error) }
                }
                .disabled(busy)
            }

            Section(header: Text("AI 可用能力")) {
                capability("查看仓库与文件", "folder.fill", .blue)
                capability("读写代码", "square.and.pencil", .indigo)
                capability("管理分支与提交", "arrow.triangle.branch", .purple)
                capability("Issue 与 PR（PR 通过 API）", "text.bubble.fill", .teal)
                capability("搜索", "magnifyingglass", .gray)
            }

            if busy { ProgressView() }
            if let error { Text(error).foregroundColor(.red) }
        }
        .navigationTitle("GitHub 连接")
    }
}

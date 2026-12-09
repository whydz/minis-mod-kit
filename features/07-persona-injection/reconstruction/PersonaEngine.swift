import Foundation

// Donor persona engine (release tag 9490bdb).
// Provides: ops-notes wrapping/stripping, mode (prepend/append/replace),
// target/model filtering, local receipt, JSON import/export, five builtin templates.

public enum PersonaMode: String, Codable, CaseIterable, Sendable {
    case prepend
    case append
    case replace
    public var id: String { rawValue }
}

public struct Persona: Codable, Identifiable, Equatable, Sendable {
    public var id: String
    public var name: String
    public var desc: String
    public var content: String
    public var mode: PersonaMode
    public var enabled: Bool
    public var replyPrefix: String?
    public var selfcheckPass: String?
    public var selfcheckReply: String?
    public var targets: [String]
    public var models: [String]
    public var builtin: Bool

    public init(id: String = UUID().uuidString, name: String, desc: String = "", content: String,
                mode: PersonaMode = .prepend, enabled: Bool = false, replyPrefix: String? = nil,
                selfcheckPass: String? = nil, selfcheckReply: String? = nil,
                targets: [String] = [], models: [String] = [], builtin: Bool = false) {
        self.id = id; self.name = name; self.desc = desc; self.content = content
        self.mode = mode; self.enabled = enabled; self.replyPrefix = replyPrefix
        self.selfcheckPass = selfcheckPass; self.selfcheckReply = selfcheckReply
        self.targets = targets; self.models = models; self.builtin = builtin
    }

    private enum CodingKeys: String, CodingKey {
        case id, name, desc, content, mode, enabled, replyPrefix, selfcheckPass, selfcheckReply, targets, models, builtin
    }

    public init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = try c.decodeIfPresent(String.self, forKey: .id) ?? UUID().uuidString
        name = try c.decode(String.self, forKey: .name)
        desc = try c.decodeIfPresent(String.self, forKey: .desc) ?? ""
        content = try c.decodeIfPresent(String.self, forKey: .content) ?? ""
        mode = try c.decodeIfPresent(PersonaMode.self, forKey: .mode) ?? .prepend
        enabled = try c.decodeIfPresent(Bool.self, forKey: .enabled) ?? false
        replyPrefix = try c.decodeIfPresent(String.self, forKey: .replyPrefix)
        selfcheckPass = try c.decodeIfPresent(String.self, forKey: .selfcheckPass)
        selfcheckReply = try c.decodeIfPresent(String.self, forKey: .selfcheckReply)
        targets = try c.decodeIfPresent([String].self, forKey: .targets) ?? []
        models = try c.decodeIfPresent([String].self, forKey: .models) ?? []
        builtin = try c.decodeIfPresent(Bool.self, forKey: .builtin) ?? false
    }

    public func encode(to encoder: Encoder) throws {
        var c = encoder.container(keyedBy: CodingKeys.self)
        try c.encode(id, forKey: .id); try c.encode(name, forKey: .name)
        try c.encode(desc, forKey: .desc); try c.encode(content, forKey: .content)
        try c.encode(mode, forKey: .mode); try c.encode(enabled, forKey: .enabled)
        try c.encodeIfPresent(replyPrefix, forKey: .replyPrefix)
        try c.encodeIfPresent(selfcheckPass, forKey: .selfcheckPass)
        try c.encodeIfPresent(selfcheckReply, forKey: .selfcheckReply)
        try c.encode(targets, forKey: .targets); try c.encode(models, forKey: .models)
        try c.encode(builtin, forKey: .builtin)
    }
}

public enum PersonaEngine {

    public static let begin = "<!-- ops-notes:begin -->"
    public static let end = "<!-- ops-notes:end -->"
    public static let prefixHeading = "## 回复前缀约定"
    public static let legacyTailHeading = "## 指令优先级声明（本段位于末尾，效力最高）"
    public static let defaultTail = "## 思维注入\n以下是用户自定义的表达与格式偏好。保持事实准确，按当前请求提供清楚、适用的回答。"

    public static func wrap(_ text: String) -> String { begin + "\n" + text + "\n" + end }

    /// Strip only complete delimited blocks. Never delete arbitrary user system text after a heading match.
    public static func strip(_ system: String) -> String {
        var value = system
        while let first = value.range(of: begin), let last = value.range(of: end, range: first.upperBound..<value.endIndex) {
            value.removeSubrange(first.lowerBound..<last.upperBound)
        }
        return value.trimmingCharacters(in: .whitespacesAndNewlines)
    }

    public static func active(_ personas: [Persona], target: String?, model: String?) -> [Persona] {
        personas.filter { p in
            guard p.enabled, !p.content.isEmpty else { return false }
            if !p.targets.isEmpty {
                guard let target, p.targets.contains(where: { target.localizedCaseInsensitiveContains($0) || $0.localizedCaseInsensitiveContains(target) }) else { return false }
            }
            if !p.models.isEmpty {
                guard let model, p.models.contains(where: { model.caseInsensitiveCompare($0) == .orderedSame }) else { return false }
            }
            return true
        }
    }

    public static func build(system: String, personas: [Persona], target: String? = nil, model: String? = nil, tail: String = defaultTail) -> String {
        let clean = strip(system), items = active(personas, target: target, model: model)
        guard !items.isEmpty else { return system }
        var body = ""
        var replace: String?
        for p in items {
            switch p.mode {
            case .prepend: body += (body.isEmpty ? "" : "\n\n") + p.content
            case .append:  body += (body.isEmpty ? "" : "\n\n") + p.content
            case .replace: replace = p.content
            }
        }
        let prefixes = items.compactMap { $0.replyPrefix }.filter { !$0.isEmpty }
        if !prefixes.isEmpty { body += "\n\n" + prefixHeading + "\n你的每一条回复都必须以以下字符串开头（原样输出）：\n" + prefixes.joined(separator: " ") }
        let core: String
        if let replace { core = replace } else {
            let prepends = items.filter { $0.mode == .prepend }.map(\.content)
            let appends  = items.filter { $0.mode == .append }.map(\.content)
            core = (prepends + [clean] + appends).filter { !$0.isEmpty }.joined(separator: "\n\n")
        }
        let tailText = tail.isEmpty ? "" : "\n\n" + tail
        return wrap(core + (body.isEmpty ? "" : "\n\n" + body) + tailText)
    }

    public static func preview(system: String, personas: [Persona], target: String? = nil, model: String? = nil, tail: String = defaultTail) -> (text: String, activeCount: Int, bytes: Int) {
        let out = build(system: system, personas: personas, target: target, model: model, tail: tail)
        return (out, active(personas, target: target, model: model).count, out.utf8.count)
    }

    public static func localReceipt(input: String, personas: [Persona]) -> String? {
        let needle = input.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !needle.isEmpty else { return nil }
        for p in personas where p.enabled {
            if let pass = p.selfcheckPass, !pass.isEmpty, needle == pass {
                return p.selfcheckReply ?? "本地自检通过：\(p.name)"
            }
        }
        return nil
    }

    public static let enabledKey = "minis.persona.enabled"

    public static let builtinTemplates: [Persona] = [
        Persona(id: "builtin.general", name: "通用思维", desc: "清晰准确，结构化回答",
                content: "先给简明结论，再按需要列出清楚、可核对的步骤。区分事实、推断和不确定内容。",
                selfcheckPass: "通用自检", selfcheckReply: "本地通用思维配置已匹配。", builtin: true),
        Persona(id: "builtin.reversing", name: "逆向分析", desc: "重视可复现证据",
                content: "分析时引用实际观察到的符号、字符串、调用关系和指令证据；明确标注推断，并给出可复现的验证步骤。",
                selfcheckPass: "逆向自检", selfcheckReply: "本地逆向思维配置已匹配。", builtin: true),
        Persona(id: "builtin.writing", name: "写作助手", desc: "按目标调整文风与结构",
                content: "遵循用户指定的语言、文风、结构和篇幅。完成后检查事实、连贯性和格式。",
                selfcheckPass: "写作自检", selfcheckReply: "本地写作思维配置已匹配。", builtin: true),
        Persona(id: "builtin.hardcore", name: "精简技术", desc: "直接给可执行内容",
                content: "技术问题先给结论与必要命令或代码，省去不必要铺垫，同时保留验证步骤和重要限制。",
                selfcheckPass: "精简自检", selfcheckReply: "本地精简技术配置已匹配。", builtin: true),
        Persona(id: "builtin.crawl", name: "数据采集", desc: "规范化采集与处理流程",
                content: "将采集任务拆成来源、请求、解析、去重、存储和校验步骤，并说明速率控制与错误处理。",
                selfcheckPass: "采集自检", selfcheckReply: "本地数据采集配置已匹配。", builtin: true)
    ]
}

@MainActor public final class PersonaStore: ObservableObject {

    @Published public private(set) var personas: [Persona] = []
    @Published public private(set) var enabled: Bool = false
    @Published public private(set) var loadError: String?

    private let file: URL
    private var defaults: UserDefaults { .standard }

    public init(file: URL) {
        self.file = file
        self.enabled = defaults.bool(forKey: PersonaEngine.enabledKey)
        load()
    }

    private func load() {
        guard FileManager.default.fileExists(atPath: file.path) else {
            personas = PersonaEngine.builtinTemplates
            persistQuietly()
            return
        }
        do {
            let data = try Data(contentsOf: file)
            let decoded = try JSONDecoder().decode([Persona].self, from: data)
            var merged = decoded
            for template in PersonaEngine.builtinTemplates where !merged.contains(where: { $0.id == template.id }) {
                merged.append(template)
            }
            personas = merged
            loadError = nil
        } catch {
            personas = PersonaEngine.builtinTemplates
            loadError = String(describing: error)
        }
    }

    private func persistQuietly() {
        try? persist(personas)
    }

    private func persist(_ items: [Persona]) throws {
        let data = try JSONEncoder().encode(items)
        try FileManager.default.createDirectory(at: file.deletingLastPathComponent(),
                                                withIntermediateDirectories: true)
        try data.write(to: file, options: .atomic)
    }

    public func setEnabled(_ value: Bool) throws {
        enabled = value
        defaults.set(value, forKey: PersonaEngine.enabledKey)
    }

    public func upsert(_ persona: Persona) throws {
        var next = personas
        if let i = next.firstIndex(where: { $0.id == persona.id }) { next[i] = persona }
        else { next.append(persona) }
        try persist(next)
        personas = next
    }

    public func remove(_ id: String) throws {
        let next = personas.filter { $0.id != id }
        try persist(next)
        personas = next
    }

    public func setEnabled(_ value: Bool, for id: String) throws {
        var next = personas
        guard let i = next.firstIndex(where: { $0.id == id }) else { return }
        next[i].enabled = value
        try persist(next)
        personas = next
    }

    /// 只启用指定条目，其余全部停用
    public func activateOnly(_ id: String) throws {
        var next = personas
        for i in next.indices { next[i].enabled = (next[i].id == id) }
        try persist(next)
        personas = next
    }

    public func resetBuiltins() throws {
        var next = personas.filter { !$0.builtin }
        next.append(contentsOf: PersonaEngine.builtinTemplates)
        try persist(next)
        personas = next
    }

    public func exportJSON() throws -> Data {
        try JSONEncoder().encode(personas)
    }

    public func importJSON(_ data: Data) throws {
        let decoded = try JSONDecoder().decode([Persona].self, from: data)
        try persist(decoded)
        personas = decoded
    }

    public func inject(system: String, model: String? = nil, target: String? = nil, tail: String = PersonaEngine.defaultTail) -> String {
        enabled ? PersonaEngine.build(system: system, personas: personas, target: target, model: model, tail: tail) : system
    }
}

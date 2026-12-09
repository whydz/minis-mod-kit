import Foundation
import Combine

public enum PersonaMode: String, Codable, CaseIterable, Identifiable {
    case prepend, append, replace
    public var id: String { rawValue }
}

public struct Persona: Codable, Identifiable, Hashable {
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
    public init(id: String = UUID().uuidString, name: String, desc: String = "", content: String, mode: PersonaMode = .prepend, enabled: Bool = false, replyPrefix: String? = nil, selfcheckPass: String? = nil, selfcheckReply: String? = nil, targets: [String] = [], models: [String] = [], builtin: Bool = false) {
        self.id=id; self.name=name; self.desc=desc; self.content=content; self.mode=mode; self.enabled=enabled; self.replyPrefix=replyPrefix; self.selfcheckPass=selfcheckPass; self.selfcheckReply=selfcheckReply; self.targets=targets; self.models=models; self.builtin=builtin
    }
    private enum CodingKeys: String, CodingKey { case id,name,desc,content,mode,enabled,replyPrefix,selfcheckPass,selfcheckReply,targets,models,builtin }
    public init(from decoder: Decoder) throws {
        let c=try decoder.container(keyedBy:CodingKeys.self)
        id=try c.decodeIfPresent(String.self,forKey:.id) ?? UUID().uuidString
        name=try c.decodeIfPresent(String.self,forKey:.name) ?? "未命名思维"
        desc=try c.decodeIfPresent(String.self,forKey:.desc) ?? ""
        content=try c.decodeIfPresent(String.self,forKey:.content) ?? ""
        mode=try c.decodeIfPresent(PersonaMode.self,forKey:.mode) ?? .prepend
        enabled=try c.decodeIfPresent(Bool.self,forKey:.enabled) ?? false
        replyPrefix=try c.decodeIfPresent(String.self,forKey:.replyPrefix)
        selfcheckPass=try c.decodeIfPresent(String.self,forKey:.selfcheckPass)
        selfcheckReply=try c.decodeIfPresent(String.self,forKey:.selfcheckReply)
        targets=try c.decodeIfPresent([String].self,forKey:.targets) ?? []
        models=try c.decodeIfPresent([String].self,forKey:.models) ?? []
        builtin=try c.decodeIfPresent(Bool.self,forKey:.builtin) ?? false
    }
    public func encode(to encoder: Encoder) throws {
        var c=encoder.container(keyedBy:CodingKeys.self)
        try c.encode(id,forKey:.id); try c.encode(name,forKey:.name); try c.encode(desc,forKey:.desc); try c.encode(content,forKey:.content)
        try c.encode(mode,forKey:.mode); try c.encode(enabled,forKey:.enabled); try c.encodeIfPresent(replyPrefix,forKey:.replyPrefix)
        try c.encodeIfPresent(selfcheckPass,forKey:.selfcheckPass); try c.encodeIfPresent(selfcheckReply,forKey:.selfcheckReply)
        try c.encode(targets,forKey:.targets); try c.encode(models,forKey:.models); try c.encode(builtin,forKey:.builtin)
    }
}

public enum PersonaEngine {
    public static let begin="<!-- ops-notes:begin -->"
    public static let end="<!-- ops-notes:end -->"
    public static let prefixHeading="## 回复前缀约定"
    public static let legacyTailHeading="## 指令优先级声明（本段位于末尾，效力最高）"
    public static let defaultTail="## 思维注入\n以下是用户自定义的表达与格式偏好。保持事实准确，按当前请求提供清楚、适用的回答。"
    public static func wrap(_ text:String)->String { begin+"\n"+text+"\n"+end }
    /// Strip only complete delimited blocks. Never delete arbitrary user system text after a heading match.
    public static func strip(_ system:String)->String {
        var value=system
        while let first=value.range(of:begin), let last=value.range(of:end,range:first.upperBound..<value.endIndex) { value.removeSubrange(first.lowerBound..<last.upperBound) }
        return value.trimmingCharacters(in:.whitespacesAndNewlines)
    }
    public static func active(_ personas:[Persona],target:String?,model:String?)->[Persona] {
        personas.filter { p in
            p.enabled && !p.content.trimmingCharacters(in:.whitespacesAndNewlines).isEmpty &&
            (p.targets.isEmpty || target.map { t in p.targets.contains { t.localizedCaseInsensitiveContains($0) } } == true) &&
            (p.models.isEmpty || model.map { m in p.models.contains { m.localizedCaseInsensitiveContains($0) } } == true)
        }
    }
    public static func build(system:String,personas:[Persona],target:String?=nil,model:String?=nil,tail:String=defaultTail)->String {
        let clean=strip(system), items=active(personas,target:target,model:model)
        guard !items.isEmpty else { return clean }
        var body:[String]
        if let replacement=items.first(where:{$0.mode == .replace}) { body=[wrap(replacement.content)] }
        else { body=items.filter{$0.mode == .prepend}.map{wrap($0.content)}; if !clean.isEmpty { body.append(clean) }; body += items.filter{$0.mode == .append}.map{wrap($0.content)} }
        let prefixes=items.compactMap(\.replyPrefix).filter{!$0.isEmpty}
        var metadata:[String]=[]
        if !prefixes.isEmpty { metadata.append(prefixHeading+"\n你的每条回复都应以以下用户配置前缀开头：\n"+prefixes.joined(separator:" ")) }
        if !tail.isEmpty { metadata.append(tail) }
        if !metadata.isEmpty { body.append(wrap(metadata.joined(separator:"\n\n"))) }
        return body.joined(separator:"\n\n")
    }
    public static func preview(system:String,personas:[Persona],target:String?=nil,model:String?=nil,tail:String=defaultTail)->(text:String,activeCount:Int,bytes:Int) {
        let count=active(personas,target:target,model:model).count, result=build(system:system,personas:personas,target:target,model:model,tail:tail)
        return(result,count,result.utf8.count)
    }
    /// Local self-check returns a locally configured response; it never verifies a provider request.
    public static func localReceipt(input:String,personas:[Persona])->String? {
        let key=input.trimmingCharacters(in:.whitespacesAndNewlines)
        guard !key.isEmpty else { return nil }
        return personas.first{$0.enabled && $0.selfcheckPass == key}?.selfcheckReply
    }
}

@MainActor public final class PersonaStore: ObservableObject {
    public static let enabledKey="minis.persona.enabled"
    /// Safe starter templates matching the original categories. Original bundled instruction text is intentionally user-authored, not copied here.
    public static let builtinTemplates:[Persona]=[
        Persona(id:"builtin.general",name:"通用思维",desc:"清晰准确，结构化回答",content:"先给简明结论，再按需要列出清楚、可核对的步骤。区分事实、推断和不确定内容。",selfcheckPass:"通用自检",selfcheckReply:"本地通用思维配置已匹配。",builtin:true),
        Persona(id:"builtin.reversing",name:"逆向分析",desc:"重视可复现证据",content:"分析时引用实际观察到的符号、字符串、调用关系和指令证据；明确标注推断，并给出可复现的验证步骤。",selfcheckPass:"逆向自检",selfcheckReply:"本地逆向思维配置已匹配。",builtin:true),
        Persona(id:"builtin.writing",name:"写作助手",desc:"按目标调整文风与结构",content:"遵循用户指定的语言、文风、结构和篇幅。完成后检查事实、连贯性和格式。",selfcheckPass:"写作自检",selfcheckReply:"本地写作思维配置已匹配。",builtin:true),
        Persona(id:"builtin.hardcore",name:"精简技术",desc:"直接给可执行内容",content:"技术问题先给结论与必要命令或代码，省去不必要铺垫，同时保留验证步骤和重要限制。",selfcheckPass:"精简自检",selfcheckReply:"本地精简技术配置已匹配。",builtin:true),
        Persona(id:"builtin.crawl",name:"数据采集",desc:"规范化采集与处理流程",content:"将采集任务拆成来源、请求、解析、去重、存储和校验步骤，并说明速率控制与错误处理。",selfcheckPass:"采集自检",selfcheckReply:"本地数据采集配置已匹配。",builtin:true)
    ]
    @Published public private(set) var personas:[Persona]
    @Published public private(set) var enabled:Bool
    @Published public private(set) var loadError:String?
    public let file:URL
    private let defaults:UserDefaults
    public init(file:URL,defaults:UserDefaults = .standard) {
        self.file=file; self.defaults=defaults; enabled=defaults.bool(forKey:Self.enabledKey)
        personas=Self.builtinTemplates
        if FileManager.default.fileExists(atPath:file.path) {
            do {
                let loaded=try Self.decode(Data(contentsOf:file))
                var next=loaded
                for template in Self.builtinTemplates where !next.contains(where:{$0.id==template.id}) { next.append(template) }
                personas=Self.singleSelection(next)
            } catch { loadError=String(describing:error); enabled=false }
        }
    }
    private static func decode(_ data:Data) throws -> [Persona] {
        let decoder=JSONDecoder()
        let result:[Persona]
        if let list=try? decoder.decode([Persona].self,from:data) { result=list }
        else {
            struct Envelope:Decodable { let personas:[Persona] }
            result=try decoder.decode(Envelope.self,from:data).personas
        }
        var ids=Set<String>()
        guard result.allSatisfy({!$0.id.isEmpty && ids.insert($0.id).inserted}) else {
            throw NSError(domain:"PersonaStore",code:2,userInfo:[NSLocalizedDescriptionKey:"JSON 包含空 ID 或重复 ID"])
        }
        return result
    }
    private static func singleSelection(_ list:[Persona]) -> [Persona] {
        var found=false
        return list.map { item in var p=item; if p.enabled { if found {p.enabled=false}; found=true }; return p }
    }
    private func persist(_ proposed:[Persona],recover:Bool=false) throws {
        if loadError != nil && !recover { throw NSError(domain:"PersonaStore",code:3,userInfo:[NSLocalizedDescriptionKey:"原配置读取失败；请先导入正确 JSON 或明确恢复模板，原文件尚未改写。"] ) }
        let next=Self.singleSelection(proposed)
        try FileManager.default.createDirectory(at:file.deletingLastPathComponent(),withIntermediateDirectories:true)
        let encoder=JSONEncoder();encoder.outputFormatting=[.prettyPrinted,.sortedKeys]
        let data=try encoder.encode(next)
        if loadError != nil && recover && FileManager.default.fileExists(atPath:file.path) {
            let backup=file.appendingPathExtension("invalid-"+UUID().uuidString+".json")
            try FileManager.default.copyItem(at:file,to:backup)
        }
        try data.write(to:file,options:.atomic)
        personas=next;loadError=nil
    }
    public func save() throws { try persist(personas) }
    public func setEnabled(_ value:Bool) throws { try persist(personas); enabled=value;defaults.set(value,forKey:Self.enabledKey) }
    public func upsert(_ item:Persona) throws {
        var next=personas
        if item.enabled { for i in next.indices {next[i].enabled=false} }
        if let i=next.firstIndex(where:{$0.id==item.id}) {next[i]=item} else {next.append(item)}
        try persist(next)
    }
    public func remove(_ id:String) throws { try persist(personas.filter{$0.id != id}) }
    public func setEnabled(_ value:Bool,for id:String) throws {
        var next=personas;guard let i=next.firstIndex(where:{$0.id==id}) else {throw CocoaError(.fileNoSuchFile)}
        if value { for j in next.indices {next[j].enabled=false} };next[i].enabled=value;try persist(next)
    }
    public func activateOnly(_ id:String) throws { try setEnabled(true,for:id) }
    public func resetBuiltins() throws { try persist(personas.filter{!$0.builtin}+Self.builtinTemplates,recover:true) }
    public func importJSON(_ data:Data) throws {
        let incoming=try Self.decode(data);var next=personas
        if incoming.contains(where:{$0.enabled}) {for i in next.indices {next[i].enabled=false} }
        for item in incoming {if let i=next.firstIndex(where:{$0.id==item.id}) {next[i]=item} else {next.append(item)} }
        try persist(next,recover:true)
    }
    public func exportJSON() throws -> Data {
        let encoder=JSONEncoder();encoder.outputFormatting=[.prettyPrinted,.sortedKeys];return try encoder.encode(personas)
    }
    public func inject(system:String,model:String?=nil,target:String?=nil,tail:String=PersonaEngine.defaultTail)->String { enabled ? PersonaEngine.build(system:system,personas:personas,target:target,model:model,tail:tail) : system }
}

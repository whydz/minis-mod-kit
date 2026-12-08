//
//  ModKitReverseTools.swift
//  build/ — 由 build/install_reverse_runtime.py 拷进 src/ios/iSH/Terminal/ModKit/
//
//  补齐 04-hook-compiler 与 01-dynamic-injector 的运行时：
//    hook_compile  → 把 HookConfig JSON 写进模板 dylib 的 __DATA,__fuckeng_hk，再 ldid 签名
//    dylib_inject  → 按 bundle id 找 PID，posix_spawn opainject <pid> <dylib> [--trustcache]
//
//  与 Reverse/** 那套的区别：不依赖 ObjC 桥接头，不依赖 core/POSIXRunner，
//  全部自包含（Foundation + Darwin），确保在 ModKit 同步组里独立编译。
//
//  GPL-3.0
//

import Foundation
import Darwin

// MARK: - 错误

public struct ModKitReverseError: LocalizedError {
    public let message: String
    public init(_ message: String) { self.message = message }
    public var errorDescription: String? { message }
}

// MARK: - Hook 模型

public enum ModKitHookType: String, Codable, CaseIterable, Sendable {
    case logMethod
    case returnConstant
    case blockMethod
    case modifyProperty
    case flexOverride
    case methodSwizzle

    public static var allNames: String { allCases.map(\.rawValue).joined(separator: " | ") }
}

public struct ModKitHookSpec: Codable, Sendable {
    public var className: String
    public var methodName: String
    public var isClassMethod: Bool
    public var hookType: ModKitHookType
    public var returnValue: String?
    public var property: String?
    public var blockBody: String?

    public init(className: String,
                methodName: String,
                isClassMethod: Bool = false,
                hookType: ModKitHookType,
                returnValue: String? = nil,
                property: String? = nil,
                blockBody: String? = nil) {
        self.className = className
        self.methodName = methodName
        self.isClassMethod = isClassMethod
        self.hookType = hookType
        self.returnValue = returnValue
        self.property = property
        self.blockBody = blockBody
    }

    enum CodingKeys: String, CodingKey {
        case className, methodName, isClassMethod, hookType, returnValue, property, blockBody
    }

    /// 容错解码：isClassMethod / returnValue / property / blockBody 可省略
    public init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        className = try c.decode(String.self, forKey: .className)
        methodName = try c.decode(String.self, forKey: .methodName)
        isClassMethod = try c.decodeIfPresent(Bool.self, forKey: .isClassMethod) ?? false
        let rawType = try c.decode(String.self, forKey: .hookType)
        guard let parsed = ModKitHookType(rawValue: rawType) else {
            throw ModKitReverseError(
                "\(className).\(methodName) has unknown hookType '\(rawType)'. Valid values: \(ModKitHookType.allNames)")
        }
        hookType = parsed
        returnValue = try c.decodeIfPresent(String.self, forKey: .returnValue)
        property = try c.decodeIfPresent(String.self, forKey: .property)
        blockBody = try c.decodeIfPresent(String.self, forKey: .blockBody)
    }
}

public struct ModKitHookConfig: Codable, Sendable {
    public var version: Int = 1
    public var engine: String = "FuckEngine"
    public var hooks: [ModKitHookSpec]

    public init(hooks: [ModKitHookSpec]) { self.hooks = hooks }
}

// MARK: - Little-endian 读取（避开 Data.withUnsafeBytes 的对齐要求）

private struct ModKitBytes {
    let d: [UInt8]

    init(_ data: Data) { d = [UInt8](data) }

    func u32(_ o: Int) -> UInt32 {
        guard o >= 0, o + 4 <= d.count else { return 0 }
        return UInt32(d[o])
            | (UInt32(d[o + 1]) << 8)
            | (UInt32(d[o + 2]) << 16)
            | (UInt32(d[o + 3]) << 24)
    }

    func u64(_ o: Int) -> UInt64 {
        guard o >= 0, o + 8 <= d.count else { return 0 }
        var v: UInt64 = 0
        for i in stride(from: o + 7, through: o, by: -1) { v = (v << 8) | UInt64(d[i]) }
        return v
    }

    func name(_ o: Int, _ n: Int) -> String {
        guard o >= 0, o + n <= d.count else { return "" }
        var scalars: [Unicode.Scalar] = []
        for i in o ..< (o + n) {
            let c = d[i]
            if c == 0 { break }
            scalars.append(Unicode.Scalar(c))
        }
        return String(String.UnicodeScalarView(scalars))
    }
}

// MARK: - Mach-O section 定位与写入

public enum ModKitMachO {
    public static let segmentName = "__DATA"
    public static let sectionName = "__fuckeng_hk"

    private static let MH_MAGIC_64: UInt32 = 0xfeed_facf
    private static let LC_SEGMENT_64: UInt32 = 0x19

    /// __DATA,__fuckeng_hk 的 (文件偏移, section 大小)
    public static func findHookSection(in data: Data) -> (offset: Int, size: Int)? {
        let b = ModKitBytes(data)
        guard b.d.count > 32, b.u32(0) == MH_MAGIC_64 else { return nil }

        let ncmds = Int(b.u32(16))
        let sizeofcmds = Int(b.u32(20))
        let commandsEnd = 32 + sizeofcmds
        guard commandsEnd <= b.d.count else { return nil }

        var cursor = 32
        for _ in 0 ..< ncmds {
            guard cursor + 8 <= commandsEnd else { break }
            let cmd = b.u32(cursor)
            let cmdsize = Int(b.u32(cursor + 4))
            guard cmdsize >= 8, cursor + cmdsize <= commandsEnd else { break }

            if cmd == LC_SEGMENT_64 {
                // segment_command_64: nsects @64
                let nsects = Int(b.u32(cursor + 64))
                var sect = cursor + 72
                for _ in 0 ..< nsects {
                    guard sect + 80 <= cursor + cmdsize else { break }
                    if b.name(sect, 16) == sectionName, b.name(sect + 16, 16) == segmentName {
                        // section_64: size @40 (u64), offset @48 (u32)
                        let size = Int(b.u64(sect + 40))
                        let offset = Int(b.u32(sect + 48))
                        guard size > 0, offset >= 0, offset + size <= b.d.count else { return nil }
                        return (offset, size)
                    }
                    sect += 80
                }
            }
            cursor += cmdsize
        }
        return nil
    }

    /// 把 JSON 写进 section，剩余补 0
    public static func writeConfiguration(_ config: ModKitHookConfig, into data: inout Data) throws {
        guard let location = findHookSection(in: data) else {
            throw ModKitReverseError(
                "模板缺少 __DATA,__fuckeng_hk section。请确认 App 包内含 FuckEngine.dylib（构建时生成）。")
        }
        let encoder = JSONEncoder()
        encoder.outputFormatting = [.sortedKeys]
        var payload = try encoder.encode(config)
        guard payload.count <= location.size else {
            throw ModKitReverseError("Hook 配置 \(payload.count) 字节，超过 section 容量 \(location.size) 字节")
        }
        while payload.count < location.size { payload.append(0) }
        data.replaceSubrange(location.offset ..< (location.offset + location.size), with: payload)
    }
}

// MARK: - 子进程

public enum ModKitSpawn {
    /// 同步跑一个可执行文件，stdout/stderr 合并到临时文件
    public static func run(_ executable: String,
                           _ arguments: [String],
                           timeout: TimeInterval = 120) -> (code: Int32, output: String) {
        guard FileManager.default.isExecutableFile(atPath: executable) else {
            return (-1, "不是可执行文件：\(executable)")
        }

        let logPath = NSTemporaryDirectory() + "modkit-spawn-\(UUID().uuidString).log"
        FileManager.default.createFile(atPath: logPath, contents: nil)
        guard let handle = FileHandle(forWritingAtPath: logPath) else {
            return (-2, "无法创建输出文件 \(logPath)")
        }
        defer { try? handle.close() }
        let fd = handle.fileDescriptor

        var actions: posix_spawn_file_actions_t?
        posix_spawn_file_actions_init(&actions)
        posix_spawn_file_actions_adddup2(&actions, fd, STDOUT_FILENO)
        posix_spawn_file_actions_adddup2(&actions, fd, STDERR_FILENO)

        var argv: [UnsafeMutablePointer<CChar>?] = ([executable] + arguments).map { strdup($0) }
        argv.append(nil)
        defer { for p in argv { if let p { free(p) } } }

        var envp: [UnsafeMutablePointer<CChar>?] = ProcessInfo.processInfo.environment
            .map { strdup("\($0.key)=\($0.value)") }
        envp.append(nil)
        defer { for p in envp { if let p { free(p) } } }

        var pid: pid_t = 0
        let rc = posix_spawn(&pid, executable, &actions, nil, &argv, &envp)
        posix_spawn_file_actions_destroy(&actions)

        guard rc == 0 else {
            return (Int32(-rc), "posix_spawn 失败 rc=\(rc)（可执行文件或权限问题）")
        }

        let deadline = Date().addingTimeInterval(timeout)
        var status: Int32 = 0
        while true {
            let waited = waitpid(pid, &status, WNOHANG)
            if waited == pid { break }
            if waited < 0 { break }
            if Date() > deadline {
                kill(pid, SIGKILL)
                _ = waitpid(pid, &status, 0)
                let out = (try? String(contentsOfFile: logPath, encoding: .utf8)) ?? ""
                return (-3, "超时 \(Int(timeout))s\n" + out)
            }
            usleep(20_000)
        }

        let output = (try? String(contentsOfFile: logPath, encoding: .utf8)) ?? ""
        try? FileManager.default.removeItem(atPath: logPath)

        let exitCode: Int32 = (status & 0x7f) == 0 ? (status >> 8) & 0xff : status & 0x7f
        return (exitCode, output)
    }
}

// MARK: - 进程查找

public enum ModKitProcTable {
    // libproc 在 Swift 里没有现成声明，直接绑符号
    @_silgen_name("proc_listallpids")
    private static func proc_listallpids(_ buffer: UnsafeMutableRawPointer?, _ buffersize: Int32) -> Int32

    @_silgen_name("proc_pidpath")
    private static func proc_pidpath(_ pid: Int32, _ buffer: UnsafeMutableRawPointer?, _ buffersize: UInt32) -> Int32

    public static func allPIDs() -> [pid_t] {
        var buffer = [pid_t](repeating: 0, count: 8192)
        let bytes = buffer.withUnsafeMutableBytes { raw -> Int32 in
            proc_listallpids(raw.baseAddress, Int32(raw.count))
        }
        guard bytes > 0 else { return [] }
        let count = min(Int(bytes) / MemoryLayout<pid_t>.size, buffer.count)
        return buffer.prefix(count).filter { $0 > 0 }
    }

    public static func executablePath(of pid: pid_t) -> String? {
        var buffer = [CChar](repeating: 0, count: 4096)
        let n = buffer.withUnsafeMutableBytes { raw -> Int32 in
            proc_pidpath(pid, raw.baseAddress, UInt32(raw.count))
        }
        guard n > 0 else { return nil }
        let path = String(cString: buffer)
        return path.isEmpty ? nil : path
    }

    /// 按 bundle id 找正在运行的目标进程（排除 PlugIns / appex）
    public static func findPIDs(bundleID: String) -> [pid_t] {
        let needle = "/\(bundleID).app/"
        let selfPID = getpid()
        return allPIDs().compactMap { pid -> pid_t? in
            guard pid != selfPID, let path = executablePath(of: pid) else { return nil }
            guard path.contains(needle) else { return nil }
            if path.contains("/PlugIns/") || path.contains(".appex/") { return nil }
            return pid
        }
    }
}

// MARK: - hook_compile

public enum ModKitHookCompiler {
    public static let outputDirectory = "/var/mobile/Documents/DynamicLibraries"
    public static let templateName = "FuckEngine"

    public static func parse(_ raw: String) throws -> [ModKitHookSpec] {
        let trimmed = raw.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmed.isEmpty, trimmed != "[]" else {
            throw ModKitReverseError("Error: 'hooks' is empty. Provide at least one hook")
        }
        guard let data = trimmed.data(using: .utf8) else {
            throw ModKitReverseError("Error: 'hooks' is not valid UTF-8")
        }
        let decoded: [ModKitHookSpec]
        do {
            decoded = try JSONDecoder().decode([ModKitHookSpec].self, from: data)
        } catch {
            throw ModKitReverseError(
                "Error: 'hooks' is not a valid hook array: \(error.localizedDescription). "
                + "Expected each item to have className and methodName.")
        }
        guard !decoded.isEmpty else {
            throw ModKitReverseError("Error: 'hooks' is empty. Provide at least one hook")
        }
        return decoded
    }

    public static func templateURL() throws -> URL {
        let fm = FileManager.default
        let bundle = Bundle.main.bundlePath as NSString
        var candidates: [String] = [
            bundle.appendingPathComponent("\(templateName).dylib"),
            bundle.appendingPathComponent("ReverseBin/\(templateName).dylib"),
            "\(outputDirectory)/\(templateName).dylib",
            "/var/jb/usr/lib/\(templateName).dylib",
        ]
        for path in candidates where fm.fileExists(atPath: path) {
            return URL(fileURLWithPath: path)
        }
        throw ModKitReverseError(
            "未找到 \(templateName).dylib 模板。需在构建阶段编译（见 docs/02-porting.md §A4）。")
    }

    static func findLdid() -> String? {
        let fm = FileManager.default
        let bundle = Bundle.main.bundlePath as NSString
        let candidates = [
            bundle.appendingPathComponent("ldid"),
            bundle.appendingPathComponent("ReverseBin/ldid"),
            "/var/jb/usr/bin/ldid",
            "/usr/bin/ldid",
            "\(outputDirectory)/ldid",
        ]
        return candidates.first { fm.isExecutableFile(atPath: $0) }
    }

    /// 生成 dylib，返回 (产物路径, hook 条数, 是否已签名)
    public static func build(hooksJSON: String, name: String = "HookPayload")
        throws -> (path: String, count: Int, signed: Bool) {
        let hooks = try parse(hooksJSON)

        let fm = FileManager.default
        try? fm.createDirectory(atPath: outputDirectory, withIntermediateDirectories: true)

        let template = try templateURL()
        var data = try Data(contentsOf: template)
        try ModKitMachO.writeConfiguration(ModKitHookConfig(hooks: hooks), into: &data)

        let safeName = name.replacingOccurrences(of: "/", with: "_")
        let output = "\(outputDirectory)/\(safeName).dylib"
        try data.write(to: URL(fileURLWithPath: output))

        var signed = false
        if let ldid = findLdid() {
            let result = ModKitSpawn.run(ldid, ["-S", output], timeout: 60)
            signed = result.code == 0
            if !signed {
                throw ModKitReverseError("ldid 签名失败（rc=\(result.code)）：\(result.output)")
            }
        }
        return (output, hooks.count, signed)
    }
}

// MARK: - dylib_inject

public enum ModKitInjector {
    static func findOpainject() -> String? {
        let fm = FileManager.default
        let bundle = Bundle.main.bundlePath as NSString
        var candidates = [
            bundle.appendingPathComponent("opainject"),
            bundle.appendingPathComponent("ReverseBin/opainject"),
            "/var/jb/basebin/opainject",
            "/var/jb/usr/bin/opainject",
            "/usr/bin/opainject",
        ]
        if let root = ProcessInfo.processInfo.environment["MINIS_JBROOT"], !root.isEmpty {
            candidates.insert("\(root)/basebin/opainject", at: 0)
            candidates.insert("\(root)/usr/bin/opainject", at: 0)
        }
        return candidates.first { fm.isExecutableFile(atPath: $0) }
    }

    public static func inject(dylibPath: String, bundleID: String, mode: String) throws -> String {
        guard FileManager.default.fileExists(atPath: dylibPath) else {
            throw ModKitReverseError("dylib 不存在：\(dylibPath)")
        }
        guard let opainject = findOpainject() else {
            throw ModKitReverseError(
                "未找到 opainject。请确认 App 包内含 opainject（ReverseBin/），或越狱环境 /var/jb/basebin/。")
        }

        let pids = ModKitProcTable.findPIDs(bundleID: bundleID)
        guard let pid = pids.first else {
            throw ModKitReverseError(
                "注入失败：目标 App 未运行（bundle id = \(bundleID)）。请先启动目标 App 再重试。")
        }

        var argv = [String(pid), dylibPath]
        if mode == "clean" { argv.append("--trustcache") }

        let result = ModKitSpawn.run(opainject, argv, timeout: 120)
        var report = """
        opainject = \(opainject)
        pid = \(pid)
        mode = \(mode)
        rc = \(result.code)
        """
        if !result.output.isEmpty { report += "\n--- 输出 ---\n\(result.output)" }
        if result.code != 0 {
            report += "\n\n注入未成功。常见原因：目标受 sandbox 限制（需 get-task-allow / task_for_pid-allow）、"
                + "dylib 架构不匹配、或 opainject 缺对应 entitlement。"
        }
        return report
    }
}

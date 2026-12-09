//
//  ModKitReverseTools.swift
//  build/ — 由 build/install_reverse_runtime.py 拷进 src/ios/iSH/Terminal/ModKit/
//
//  作用：
//    1. 提供 hook_compile / dylib_inject 两个 AI 工具的分发实现
//    2. 提供 04 模板 dylib 的 Mach-O section 写入（原封 HookKit 的 MachOEditor 等价实现）
//    3. 提供 ModKitProcTable（进程查找），供 ModKitShim 复用
//
//  重要：hook 配置的解析与模型定义**不在本文件**，而是由 features/04 的
//  HookKit.swift（作者原封源码）提供，本文件只做桥接。
//
//  GPL-3.0
//

import Foundation
import Darwin

// MARK: - 错误（原封 core/ToolError.swift 会提供 ToolError，这里只补一个本地类型）

public struct ModKitReverseError: LocalizedError {
    public let message: String
    public init(_ message: String) { self.message = message }
    public var errorDescription: String? { message }
}

// MARK: - Little-endian 读取（避开 Data.withUnsafeBytes 对齐要求）

private struct ModKitBytes {
    let d: [UInt8]
    init(_ data: Data) { d = [UInt8](data) }

    func u32(_ o: Int) -> UInt32 {
        guard o >= 0, o + 4 <= d.count else { return 0 }
        return UInt32(d[o]) | (UInt32(d[o + 1]) << 8)
            | (UInt32(d[o + 2]) << 16) | (UInt32(d[o + 3]) << 24)
    }

    func u64(_ o: Int) -> UInt64 {
        guard o >= 0, o + 8 <= d.count else { return 0 }
        var v: UInt64 = 0
        for i in stride(from: o + 7, through: o, by: -1) { v = (v << 8) | UInt64(d[i]) }
        return v
    }

    func name(_ o: Int, _ n: Int) -> String {
        guard o >= 0, o + n <= d.count else { return "" }
        var s: [Unicode.Scalar] = []
        for i in o ..< (o + n) {
            let c = d[i]
            if c == 0 { break }
            s.append(Unicode.Scalar(c))
        }
        return String(String.UnicodeScalarView(s))
    }
}

// MARK: - 进程表（ModKitShim 与 dylib_inject 共用）

public enum ModKitProcTable {
    private typealias ListAllFn = @convention(c) (UnsafeMutableRawPointer?, Int32) -> Int32
    private typealias PidPathFn = @convention(c) (Int32, UnsafeMutableRawPointer?, UInt32) -> Int32

    private static let rtldDefault = UnsafeMutableRawPointer(bitPattern: -2)

    private static let proc_listallpids: ListAllFn = {
        guard let sym = dlsym(rtldDefault, "proc_listallpids") else { return { _, _ in -1 } }
        return unsafeBitCast(sym, to: ListAllFn.self)
    }()

    private static let proc_pidpath: PidPathFn = {
        guard let sym = dlsym(rtldDefault, "proc_pidpath") else { return { _, _, _ in -1 } }
        return unsafeBitCast(sym, to: PidPathFn.self)
    }()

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

// MARK: - Mach-O __DATA,__fuckeng_hk 写入

public enum ModKitMachO {
    public static let segmentName = "__DATA"
    public static let sectionName = "__fuckeng_hk"

    private static let MH_MAGIC_64: UInt32 = 0xfeed_facf
    private static let LC_SEGMENT_64: UInt32 = 0x19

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
                let nsects = Int(b.u32(cursor + 64))
                var sect = cursor + 72
                for _ in 0 ..< nsects {
                    guard sect + 80 <= cursor + cmdsize else { break }
                    if b.name(sect, 16) == sectionName, b.name(sect + 16, 16) == segmentName {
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

    /// 把任意 Encodable 配置写进 section，剩余补 0
    public static func writePayload(_ payload: Data, into data: inout Data) throws {
        guard let location = findHookSection(in: data) else {
            throw ModKitReverseError(
                "模板缺少 __DATA,__fuckeng_hk section。请确认 App 包内含 FuckEngine.dylib（构建时生成）。")
        }
        guard payload.count <= location.size else {
            throw ModKitReverseError("Hook 配置 \(payload.count) 字节，超过 section 容量 \(location.size) 字节")
        }
        var padded = payload
        while padded.count < location.size { padded.append(0) }
        data.replaceSubrange(location.offset ..< (location.offset + location.size), with: padded)
    }
}

// MARK: - 子进程

public enum ModKitSpawn {
    public static func run(_ executable: String,
                           _ arguments: [String],
                           timeout: TimeInterval = 120) -> (code: Int32, output: String) {
        guard FileManager.default.isExecutableFile(atPath: executable) else {
            return (-1, "不是可执行文件：\(executable)")
        }
        let logPath = NSTemporaryDirectory() + "modkit-spawn-\(UUID().uuidString).log"
        FileManager.default.createFile(atPath: logPath, contents: nil)
        guard let handle = FileHandle(forWritingAtPath: logPath) else {
            return (-2, "无法创建输出文件")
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
        guard rc == 0 else { return (Int32(-rc), "posix_spawn 失败 rc=\(rc)") }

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

// MARK: - 模板查找 / 签名（04 原封 HookConfigBuilder 会用 ldid，这里复用它需要的路径探测）

public enum ModKitToolchain {
    public static let templateName = "FuckEngine"

    public static func templateURL() throws -> URL {
        let fm = FileManager.default
        let bundle = Bundle.main.bundlePath as NSString
        let candidates: [String] = [
            bundle.appendingPathComponent("\(templateName).dylib"),
            bundle.appendingPathComponent("ReverseBin/\(templateName).dylib"),
            ModKitBundleLocator.locate("\(templateName).dylib") ?? "",
            "\(Bundle.main.bundlePath)/../../Documents/DynamicLibraries/\(templateName).dylib",
        ]
        for path in candidates where !path.isEmpty && fm.fileExists(atPath: path) {
            return URL(fileURLWithPath: path)
        }
        throw ModKitReverseError(
            "未找到 \(templateName).dylib 模板。需在构建阶段编译（见 docs/02-porting.md §A4）。")
    }

    public static func findLdid() -> String? {
        let fm = FileManager.default
        let bundle = Bundle.main.bundlePath as NSString
        let candidates: [String] = [
            bundle.appendingPathComponent("ldid"),
            bundle.appendingPathComponent("ReverseBin/ldid"),
            ModKitBundleLocator.locate("ldid") ?? "",
            "/var/jb/usr/bin/ldid",
            "/usr/bin/ldid",
        ]
        return candidates.first { !$0.isEmpty && fm.isExecutableFile(atPath: $0) }
    }
}

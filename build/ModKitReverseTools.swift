//
//  ModKitReverseTools.swift
//  build/ — 由 build/install_reverse_runtime.py 拷进 src/ios/iSH/Terminal/ModKit/
//
//  只保留一件事：ModKitProcTable（进程查找）。
//  它被 ModKitShim.swift 的 FuckDynamicInjector.findPID 使用。
//
//  已删除的冗余（2026-12-09）：
//    ModKitMachO      → 上游 HookKit.swift 自带 MachOEditor，功能完全重叠
//    ModKitSpawn      → 上游 core/POSIXRunner.swift 已提供 POSIX.run
//    ModKitToolchain  → 上游 HookKit.swift 的 HookConfigBuilder 自带 templateURL/findLdid
//    ModKitReverseError → 无任何引用
//
//  GPL-3.0
//

import Foundation
import Darwin

// MARK: - 进程表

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

// MMKIOS26Compat.swift — Liquid Glass 编译期兼容垫片
//
// 上游 OpenMinis 用 `if #available(iOS 26.0, *) { .glassEffect(.regular, in:) }
// else { 材质降级 }` 保护 iOS 26 的 Liquid Glass。`#available` 只作用于运行期，
// 编译期仍要求符号在 SDK 中存在；Xcode 16（Swift < 6.2）的 iOS 18 SDK 没有
// `glassEffect` / `Glass.regular` / `Shape.capsule`，于是整个模块编译失败。
//
// 这里在旧编译器下提供签名等价的桩：能编译、不改变任何运行期行为。
// iOS 26 设备上分支判定为真，会走垫片的材质渲染；iOS 16–25 仍走 else 分支。
// 用 Xcode 26 构建时（Swift 6.2+）本文件整体不参与编译，真实 API 生效。

#if compiler(<6.2)
import SwiftUI

/// 对应 iOS 26 `Glass` 的 `.regular` / `.interactive()`。
struct MMKGlassStyle {
    var allowsHitTesting = true

    func interactive() -> MMKGlassStyle {
        var copy = self
        copy.allowsHitTesting = true
        return copy
    }

    static var regular: MMKGlassStyle { MMKGlassStyle() }
}

extension Shape where Self == Capsule {
    /// 对应 `glassEffect(_:in: .capsule)` 的简写形式。
    static var capsule: Capsule { Capsule() }
}

extension View {
    /// 与 iOS 26 的 `glassEffect(_:in:)` 同签名，退化为超薄材质。
    @ViewBuilder
    func glassEffect<S: Shape>(_ style: MMKGlassStyle = .regular, in shape: S) -> some View {
        background(.ultraThinMaterial, in: shape)
    }
}
#endif

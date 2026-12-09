// iOS 26 Liquid Glass 编译期垫片（仅 Xcode 16 / Swift < 6.2 生效）
#if compiler(<6.2)
import SwiftUI

struct Glass {
    private var tintColor: Color?
    static var regular: Glass { Glass() }
    func tint(_ color: Color) -> Glass { var c = self; c.tintColor = color; return c }
    func interactive(_ isEnabled: Bool = true) -> Glass { self }
    var resolvedStyle: AnyShapeStyle {
        if let tintColor { return AnyShapeStyle(tintColor.opacity(0.22)) }
        return AnyShapeStyle(.ultraThinMaterial)
    }
}

extension Shape where Self == Capsule { static var capsule: Capsule { Capsule() } }
extension Shape where Self == Circle { static var circle: Circle { Circle() } }

extension View {
    @ViewBuilder
    func glassEffect<S: Shape>(_ glass: Glass = .regular, in shape: S) -> some View {
        background(glass.resolvedStyle, in: shape)
    }
    func glassEffectID<ID: Hashable>(_ id: ID, in namespace: Namespace.ID) -> some View { self }
    func scrollEdgeEffectHidden(_ hidden: Bool = true, for edges: Edge.Set = .all) -> some View { self }
}
#endif

// iOS 26 Liquid Glass compile-time shim (active only on Xcode 16 / Swift < 6.2)
#if compiler(<6.2)
import SwiftUI

struct Glass {
    private var tintColor: Color?
    static var regular: Glass { Glass() }
    static var clear: Glass { Glass() }
    func tint(_ color: Color) -> Glass { var c = self; c.tintColor = color; return c }
    func interactive(_ isEnabled: Bool = true) -> Glass { self }
    func interactive() -> Glass { self }
    var resolvedStyle: AnyShapeStyle {
        if let tintColor { return AnyShapeStyle(tintColor.opacity(0.22)) }
        return AnyShapeStyle(.ultraThinMaterial)
    }
}

extension Shape where Self == Capsule { static var capsule: Capsule { Capsule() } }
extension Shape where Self == Circle { static var circle: Circle { Circle() } }
extension Shape where Self == Rectangle { static var rectangle: Rectangle { Rectangle() } }
extension Shape where Self == RoundedRectangle {
    static func rect(cornerRadius: CGFloat) -> RoundedRectangle {
        RoundedRectangle(cornerRadius: cornerRadius, style: .continuous)
    }
}

extension View {
    func glassEffect<S: Shape>(_ glass: Glass, in shape: S) -> some View {
        background(glass.resolvedStyle, in: shape)
    }
    func glassEffect(_ glass: Glass = .regular) -> some View {
        background(glass.resolvedStyle, in: Capsule())
    }
    func glassEffectID<ID: Hashable>(_ id: ID, in namespace: Namespace.ID) -> some View { self }
    func glassEffectUnion<ID: Hashable>(id: ID, namespace: Namespace.ID) -> some View { self }
    func glassEffectTransition(_ transition: AnyTransition) -> some View { self }
    func scrollEdgeEffectHidden(_ hidden: Bool = true, for edges: Edge.Set = .all) -> some View { self }
    func scrollEdgeEffectStyle<S: Hashable>(_ style: S, for edges: Edge.Set = .all) -> some View { self }
}
#endif

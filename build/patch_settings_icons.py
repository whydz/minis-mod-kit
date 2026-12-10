#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""patch_settings_icons.py — 扩展功能页圆形图标 + 思维注入打磨版 + 状态文案。

## 一、圆形图标

`SettingsSheet` 里每一个入口都是这个规格：

    Image(systemName: symbol)
        .font(.system(size: 9))
        .foregroundStyle(.white)
        .frame(width: 21, height: 21)
        .background(color, in: Circle())

扩展功能页当时是纯文字 `NavigationLink("宿主访问")`，与上游风格不一致。
这里给每一项配上同规格圆形图标，并按内容类型取色。GitHub 连接页的
「AI 可用能力」也已在 features/15 里改成同样的圆形写法。

## 二、思维注入

当前挂的是 `ModKitPersonaView`——为跑通编译写的简化版（Toggle + TextEditor）。
上游 `07-persona-injection` 的 `PersonaSettingsView` 才是打磨版：总开关 +
状态行 + 说明文字 + 清单 + 基本信息 + 正文与注入位置 + 回复与本地自检 +
目标与模型筛选 + 预览。

`integrate_latest.py` 已把 07 源码经 MMK 前缀改名拷进同步组，类型名是
`MMKPersonaSettingsView` / `MMKPersonaStore`。这里只换入口。

## 三、状态文案

上游写「已启用 · 范围待匹配」，把内部实现细节暴露给用户；改成直白的
「已启用 / 未启用」，图标保持原样。

幂等：已含标记则跳过；锚点命中次数 ≠ 1 只 warn 不中断。
"""

import pathlib
import sys

MARK = '[modkit-ui]'
REL = 'src/ios/iSH/Terminal/ModKit/ModKitIntegration.swift'

HELPER = '''    // [modkit-ui] 与 SettingsSheet 内的圆形图标完全同规格：9pt 白色符号，
    // 21×21 圆形底。按内容类型取色，同一类目用同一色系。
    private func modkit_row<D: View>(_ title: String, _ symbol: String, _ color: Color,
                                     @ViewBuilder destination: @escaping () -> D) -> some View {
        NavigationLink {
            destination()
        } label: {
            Label {
                Text(title)
            } icon: {
                Image(systemName: symbol)
                    .font(.system(size: 9))
                    .foregroundStyle(.white)
                    .frame(width: 21, height: 21)
                    .background(color, in: Circle())
            }
        }
    }

'''

ROWS = [
    ('            NavigationLink("宿主访问") { MMKHostAccessSettingsView(manager: ModKitRuntime.host) }',
     '            modkit_row("宿主访问", "externaldrive.fill", .blue) { MMKHostAccessSettingsView(manager: ModKitRuntime.host) }'),
    ('            NavigationLink("GitHub 连接") { MMKGitHubSettingsView(service: ModKitRuntime.github) }',
     '            modkit_row("GitHub 连接", "chevron.left.forwardslash.chevron.right", .indigo) { MMKGitHubSettingsView(service: ModKitRuntime.github) }'),
    ('            NavigationLink("终端") { MMKTerminalSettingsView(settings: ModKitRuntime.terminal) }',
     '            modkit_row("终端", "terminal.fill", .gray) { MMKTerminalSettingsView(settings: ModKitRuntime.terminal) }'),
    ('            NavigationLink("上下文窗口") { MMKContextLimitSettingsView(settings: ModKitRuntime.context) }',
     '            modkit_row("上下文窗口", "rectangle.expand.vertical", .teal) { MMKContextLimitSettingsView(settings: ModKitRuntime.context) }'),
    ('            NavigationLink("逆向分析") { MMKAnalysisSettingsView(settings: ModKitRuntime.analysis) }',
     '            modkit_row("逆向分析", "binoculars.fill", .orange) { MMKAnalysisSettingsView(settings: ModKitRuntime.analysis) }'),
    ('            NavigationLink("思维注入") { ModKitPersonaView() }',
     '            modkit_row("思维注入", "sparkles", .pink) { ModKitPersonaDestination() }'),
    ('            NavigationLink("动态注入器") { ModKitInjectorView() }',
     '            modkit_row("动态注入器", "syringe.fill", .red) { ModKitInjectorView() }'),
    ('            NavigationLink("Hook 编译器") { ModKitHookView() }',
     '            modkit_row("Hook 编译器", "wrench.adjustable.fill", .purple) { ModKitHookView() }'),
    ('            NavigationLink("自签/注入工具包") { ModKitSideloadView() }',
     '            modkit_row("自签/注入工具包", "shippingbox.fill", .brown) { ModKitSideloadView() }'),
    ('            NavigationLink("反检测脚本") { ModKitStealthSettingsView() }',
     '            modkit_row("反检测脚本", "eye.slash.fill", .green) { ModKitStealthSettingsView() }'),
]

TARGET_OLD = '''            NavigationLink("目标 App 管理") {
                MMKTargetAppsView(catalog: MMKDirectoryAppCatalog(roots:[URL(fileURLWithPath:"/var/containers/Bundle/Application")]), delivery: MMKBinaryDelivery(workspace: FileManager.default.temporaryDirectory.appendingPathComponent("ModKitDelivery")))
            }'''
TARGET_NEW = '''            modkit_row("目标 App 管理", "square.grid.2x2.fill", .cyan) {
                MMKTargetAppsView(catalog: MMKDirectoryAppCatalog(roots:[URL(fileURLWithPath:"/var/containers/Bundle/Application")]), delivery: MMKBinaryDelivery(workspace: FileManager.default.temporaryDirectory.appendingPathComponent("ModKitDelivery")))
            }'''

PERSONA_HELPER = '''// [modkit-ui] 思维注入入口：优先挂上游打磨版 PersonaSettingsView；
// 配置文件读不出来时退回说明文字，不留白屏。
@MainActor struct ModKitPersonaDestination: View {
    var body: some View {
        Group {
            if let store = ModKitRuntime.persona {
                MMKPersonaSettingsView(store: store)
            } else {
                Form {
                    Section(header: Text("配置读取错误")) {
                        Text("无法读取 ModKit/Personas.json。请检查 App 容器是否可写。")
                            .font(.caption)
                            .foregroundStyle(.red)
                    }
                }
                .navigationTitle("思维注入")
            }
        }
    }
}

'''

PERSONA_OLD = ('Label(armed ? "已启用 · 范围待匹配" : "未生效", '
               'systemImage: armed ? "checkmark.shield.fill" : "shield")')
PERSONA_NEW = ('Label(armed ? "已启用" : "未启用", '
               'systemImage: armed ? "checkmark.shield.fill" : "shield")')


def log(msg):
    print('[*] ' + msg, flush=True)


def warn(msg):
    print('[!] ' + msg, flush=True)


def fix_persona_label(dest):
    """「已启用 · 范围待匹配」把内部实现细节暴露给用户；改成「已启用 / 未启用」。"""
    total = 0
    for path in sorted(dest.glob('*.swift')):
        text = path.read_text(encoding='utf-8')
        if PERSONA_NEW in text or PERSONA_OLD not in text:
            continue
        if text.count(PERSONA_OLD) != 1:
            warn('%s 文案锚点命中 %d 次，跳过'
                 % (path.name, text.count(PERSONA_OLD)))
            continue
        path.write_text(text.replace(PERSONA_OLD, PERSONA_NEW, 1),
                        encoding='utf-8')
        total += 1
        log('%s: 状态文案 → 已启用/未启用' % path.name)
    if not total:
        log('思维注入文案无需处理')
    return total


def main():
    upstream = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else 'upstream')
    path = upstream / REL
    if not path.exists():
        warn('缺 %s' % REL)
        return 0

    dest = path.parent
    text = path.read_text(encoding='utf-8')
    if MARK in text:
        log('扩展功能页已带圆形图标')
        fix_persona_label(dest)
        return 0

    anchor = 'struct ModKitSettingsView: View {\n    var body: some View {'
    if anchor not in text:
        warn('ModKitSettingsView 锚点未命中，跳过')
        return 0
    text = text.replace(
        anchor,
        'struct ModKitSettingsView: View {\n' + HELPER + '    var body: some View {',
        1)

    done = 0
    for old, new in ROWS:
        if new in text:
            continue
        if old in text:
            text = text.replace(old, new, 1)
            done += 1
        else:
            warn('未命中: %s' % old.strip()[:52])

    if TARGET_NEW not in text and TARGET_OLD in text:
        text = text.replace(TARGET_OLD, TARGET_NEW, 1)
        done += 1

    if 'ModKitPersonaDestination' not in text:
        text = text.rstrip('\n') + '\n\n' + PERSONA_HELPER

    path.write_text(text, encoding='utf-8')
    log('扩展功能页：%d 个入口加圆形图标，思维注入改用打磨版' % done)

    fix_persona_label(dest)
    return done


if __name__ == '__main__':
    sys.exit(0 if main() is not None else 1)

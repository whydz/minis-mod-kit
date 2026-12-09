"""思维注入文案补丁 —— 从 install_reverse_runtime 拆出以控制文件体积。"""
PERSONA_OLD = ('    private var armed: Bool { store.enabled && '
               'store.personas.contains { $0.enabled && !$0.content.isEmpty } }')

PERSONA_NEW = (
    '    private var activePersona: MMKPersona? {\n'
    '        guard store.enabled else { return nil }\n'
    '        return store.personas.first { $0.enabled && !$0.content.isEmpty }\n'
    '    }\n'
    '    private var armed: Bool { activePersona != nil }'
)


def patch_persona_label(dest, log, warn):
    """思维注入状态行：已启用 · 范围待匹配 → 已启用·<清单名>。"""
    files = sorted(dest.glob('*PersonaViews.swift'))
    if not files:
        warn('[07 UI] 未找到 PersonaViews 副本，跳过')
        return False

    path = files[0]
    text = path.read_text(encoding='utf-8')

    if 'activePersona' in text:
        log('[07 UI] 已处理过')
        return False

    if PERSONA_OLD not in text:
        warn('[07 UI] 未匹配 armed 定义，跳过')
        return False

    text = text.replace(PERSONA_OLD, PERSONA_NEW, 1)
    text = text.replace(
        '"已启用 · 范围待匹配"',
        '"已启用·\\(activePersona?.name ?? "未命名")"')
    text = text.replace(
        '"清单同时只启用一份。是否实际匹配还取决于正文、目标和模型筛选。"',
        '"清单同时只启用一份。目标与模型筛选在「编辑」页配置。"')

    path.write_text(text, encoding='utf-8')
    log('[07 UI] armed + Label + 副标题 三处同步 ✓')
    return True

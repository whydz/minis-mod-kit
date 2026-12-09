"""Adapt upstream sources to the iOS SDK actually installed on the runner.

Upstream targets Xcode 26 / iOS 26 SDK.  The macOS arm64 runner pool has been
unavailable for hours, so the only runner that starts is macos-15-intel with
Xcode 16 / iOS 18 SDK.  Every symbol below is new in the iOS 26 SDK and the
`#available(iOS 26.0, *)` guards do not help: availability is a runtime check,
the declaration still has to type-check against the SDK.

Each patch is skipped when the SDK already provides the API, so the same script
is a no-op on a modern toolchain.  Every patch is also idempotent.
"""
import pathlib
import re
import subprocess
import sys

MARK = 'modkitBody'


# ---------------------------------------------------------------- utilities

def brace_match(text, open_idx):
    depth = 0
    i = open_idx
    n = len(text)
    while i < n:
        ch = text[i]
        if ch == '"':
            i += 1
            while i < n:
                if text[i] == '\\':
                    i += 2
                    continue
                if text[i] == '"':
                    i += 1
                    break
                i += 1
            continue
        if text.startswith('//', i):
            j = text.find('\n', i)
            i = j if j >= 0 else n
            continue
        if text.startswith('/*', i):
            j = text.find('*/', i + 2)
            i = (j + 2) if j >= 0 else n
            continue
        if ch == '{':
            depth += 1
        elif ch == '}':
            depth -= 1
            if depth == 0:
                return i
        i += 1
    return -1


def replace_body(text, signature, new_body):
    """Replace the body of `signature` (a declaration ending with '{')."""
    at = text.find(signature)
    if at < 0:
        return text, False
    open_idx = text.index('{', at + len(signature) - 1)
    close_idx = brace_match(text, open_idx)
    if close_idx < 0:
        raise SystemExit('unbalanced braces after %r' % signature)
    return text[:open_idx + 1] + new_body + text[close_idx:], True


def drop_decl(text, signature, drop_available_line=True):
    at = text.find(signature)
    if at < 0:
        return text, False
    open_idx = text.index('{', at + len(signature) - 1)
    close_idx = brace_match(text, open_idx)
    if close_idx < 0:
        raise SystemExit('unbalanced braces after %r' % signature)
    start = text.rfind('\n', 0, at) + 1
    end = close_idx + 1
    if end < len(text) and text[end] == '\n':
        end += 1
    if drop_available_line:
        prev = text.rfind('\n', 0, start - 1) + 1
        line = text[prev:start].strip()
        if line.startswith('@available(iOS 26'):
            start = prev
    return text[:start] + text[end:], True


# ------------------------------------------------------------------ patches

def patch_intent_dialogs(root, log):
    """`dialog:` takes a LocalizedStringResource; its Substring interpolation
    only exists in the iOS 26 SDK.  Wrap in String()."""
    total = 0
    for path in sorted(root.rglob('*Intent.swift')):
        text = path.read_text(encoding='utf-8')
        old = 'dialog: "\\(responseText.prefix(500))"'
        new = 'dialog: "\\(String(responseText.prefix(500)))"'
        hits = text.count(old)
        if hits:
            path.write_text(text.replace(old, new), encoding='utf-8')
            total += hits
    if total:
        log('intent dialogs: %d interpolation(s) wrapped in String()' % total)
    return total


def patch_keepalive(root, log):
    """BGContinuedProcessingTask / BGContinuedProcessingTaskRequest are iOS 26
    only.  Keep the class, switch the feature off."""
    path = root / 'Agent' / 'Background' / 'BackgroundKeepAliveManager.swift'
    if not path.exists():
        log('keep-alive: file missing, skipped')
        return 0
    text = path.read_text(encoding='utf-8')
    if 'BGContinuedProcessingTask' not in text:
        return 0
    edits = 0

    text, ok = replace_body(
        text,
        'private func submitContinuedTask(caller: String) {',
        '\n        // [modkit-ios18] BGContinuedProcessingTask needs the iOS 26 SDK.\n'
        '        continuedUnavailableThisRun = true\n    ')
    edits += 1 if ok else 0

    text, ok = drop_decl(
        text,
        'private func continuedTaskStarted(_ task: BGContinuedProcessingTask, id: String, hold: DispatchSemaphore) {')
    edits += 1 if ok else 0

    text, ok = drop_decl(text, 'private func tickContinuedProgress() {')
    edits += 1 if ok else 0

    old = ('        guard #available(iOS 26.0, *), let task = continuedTask as? BGContinuedProcessingTask else { return }\n'
           '        continuedTask = nil\n'
           '        task.progress.completedUnitCount = task.progress.totalUnitCount\n'
           '        task.setTaskCompleted(success: success)\n')
    new = ('        // [modkit-ios18] no continued task without the iOS 26 SDK\n'
           '        continuedTask = nil\n')
    if old in text:
        text = text.replace(old, new, 1)
        edits += 1

    path.write_text(text, encoding='utf-8')
    left = 0
    for line in text.split('\n'):
        left += line.split('//')[0].count('BGContinuedProcessingTask')
    log('keep-alive: %d edit(s), %d symbol reference(s) left' % (edits, left))
    if left:
        raise SystemExit('keep-alive: BGContinuedProcessingTask still referenced %d time(s)' % left)
    return edits


def patch_alarm_bridge(root, log):
    """AlarmOffloadBridge lives behind `#if canImport(AlarmKit)`; the call site
    in ContentView+Navigation is not guarded, so it fails without the SDK."""
    path = root / 'Views' / 'ContentView' / 'ContentView+Navigation.swift'
    if not path.exists():
        log('alarm bridge: file missing, skipped')
        return 0
    text = path.read_text(encoding='utf-8')
    if '#if canImport(AlarmKit)' in text:
        return 0
    sig = 'private func _fetchAlarmsImpl() {'
    at = text.find(sig)
    if at < 0:
        log('alarm bridge: signature missing, skipped')
        return 0
    open_idx = text.index('{', at + len(sig) - 1)
    close_idx = brace_match(text, open_idx)
    body = text[open_idx + 1:close_idx]
    guarded = ('\n#if canImport(AlarmKit)' + body.rstrip('\n')
               + '\n#else\n        // [modkit-ios18] AlarmKit requires the iOS 26 SDK: no alarm list here.\n#endif\n    ')
    text = text[:open_idx + 1] + guarded + text[close_idx:]
    path.write_text(text, encoding='utf-8')
    log('alarm bridge: call site guarded with canImport(AlarmKit)')
    return 1


def patch_content_body(root, log):
    """`ContentView.body` is one 890-line expression; Xcode 16's type checker
    gives up on it.  Split the modifier chain into a few computed properties."""
    path = root / 'Views' / 'ContentView' / 'ContentView.swift'
    if not path.exists():
        log('content view: file missing, skipped')
        return 0
    text = path.read_text(encoding='utf-8')
    if MARK in text:
        return 0
    anchor = text.find('static let pendingBackgroundNavigationTTL: TimeInterval = 90')
    if anchor < 0:
        log('content view: anchor missing, skipped')
        return 0
    at = text.find('    var body: some View {', anchor)
    if at < 0:
        log('content view: body missing, skipped')
        return 0
    open_idx = text.index('{', at + len('    var body: some View '))
    close_idx = brace_match(text, open_idx)
    if close_idx < 0:
        raise SystemExit('content view: unbalanced body')

    inner = text[open_idx + 1:close_idx]
    lines = inner.split('\n')
    cands = []
    for i, line in enumerate(lines):
        if not re.match(r'^        \.[A-Za-z]', line):
            continue
        prev = ''
        for j in range(i - 1, -1, -1):
            if lines[j].strip():
                prev = lines[j].rstrip()
                break
        if prev.endswith(')') or prev.endswith('}'):
            cands.append(i)
    if len(cands) < 5:
        log('content view: only %d split points, left as is' % len(cands))
        return 0

    chunks = 8
    total = len(lines)
    picks = []
    for k in range(1, chunks):
        target = k * total / chunks
        picks.append(min(cands, key=lambda i: abs(i - target)))
    picks = sorted(set(picks))
    chunks = len(picks) + 1
    bounds = [0] + picks + [len(lines)]
    parts = []
    for k in range(chunks):
        chunk = lines[bounds[k]:bounds[k + 1]]
        while chunk and not chunk[0].strip():
            chunk.pop(0)
        while chunk and not chunk[-1].strip():
            chunk.pop()
        if not chunk:
            raise SystemExit('content view: empty chunk %d' % (k + 1))
        parts.append(chunk)

    out = ['    var body: some View {', '        %s%d' % (MARK, chunks), '    }', '',
           '    // [modkit-ios18] The chain below is the original `body`, split so the',
           '    // Xcode 16 type checker can solve each modifier run on its own.',
           '    // Rejoin them and the view hierarchy is byte for byte the same.']
    for k in range(chunks, 0, -1):
        out.append('    private var %s%d: some View {' % (MARK, k))
        if k > 1:
            out.append('        %s%d' % (MARK, k - 1))
        out.extend(parts[k - 1])
        out.append('    }')
        out.append('')
    out.pop()
    new_block = '\n'.join(out)
    text = text[:at] + new_block + text[close_idx + 1:]
    path.write_text(text, encoding='utf-8')
    log('content view: body split into %d chunks at %s' % (chunks, [b + 1 for b in picks]))
    return 1


# --------------------------------------------------------------------- main

def sdk_major():
    try:
        out = subprocess.run(['xcrun', '--sdk', 'iphoneos', '--show-sdk-version'],
                             capture_output=True, text=True, timeout=120)
        ver = out.stdout.strip()
    except Exception:
        return 0, ''
    if not ver:
        return 0, ''
    try:
        return int(ver.split('.')[0]), ver
    except ValueError:
        return 0, ver


def main():
    root = pathlib.Path('upstream/src/ios')
    for i, arg in enumerate(sys.argv):
        if arg == '--upstream' and i + 1 < len(sys.argv):
            root = pathlib.Path(sys.argv[i + 1]) / 'src' / 'ios'
    if not root.is_dir():
        print('no source at %s' % root)
        return 2
    major, ver = sdk_major()
    print('iphoneos SDK: %s (major %s)' % (ver or 'unknown', major or 'unknown'))

    def log(msg):
        print('  ' + msg)

    if major >= 26:
        print('SDK provides the iOS 26 APIs: nothing to adapt')
        return 0

    total = 0
    for step in (patch_intent_dialogs, patch_keepalive,
                 patch_alarm_bridge, patch_content_body):
        total += step(root, log)
    print('adapted %d site(s) for the iOS 18 SDK' % total)
    return 0


if __name__ == '__main__':
    sys.exit(main())

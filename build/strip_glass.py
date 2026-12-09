import pathlib
import re
import sys

PAREN_CALLS = [
    '.glassEffect(',
    '.glassEffectID(',
    '.glassEffectUnion(',
    '.glassEffectTransition(',
    '.scrollEdgeEffectStyle(',
    '.scrollEdgeEffectHidden(',
    '.backgroundExtensionEffect(',
]
NAME_CALLS = [
    'GlassEffectContainer(',
    'GlassEffectContainer {',
]


def blank_comments(text):
    out = list(text)
    i, n = 0, len(text)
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
        if ch == '/' and i + 1 < n:
            if text[i + 1] == '/':
                while i < n and text[i] != '\n':
                    out[i] = ' '
                    i += 1
                continue
            if text[i + 1] == '*':
                out[i] = out[i + 1] = ' '
                i += 2
                while i < n - 1 and not (text[i] == '*' and text[i + 1] == '/'):
                    if text[i] != '\n':
                        out[i] = ' '
                    i += 1
                if i < n - 1:
                    out[i] = out[i + 1] = ' '
                    i += 2
                continue
        i += 1
    return ''.join(out)


def match_paren(text, open_idx):
    depth = 0
    i = open_idx
    n = len(text)
    while i < n:
        if text[i] == '(':
            depth += 1
        elif text[i] == ')':
            depth -= 1
            if depth == 0:
                return i
        i += 1
    return -1


def match_brace(text, open_idx):
    depth = 0
    i = open_idx
    n = len(text)
    while i < n:
        if text[i] == '{':
            depth += 1
        elif text[i] == '}':
            depth -= 1
            if depth == 0:
                return i
        i += 1
    return -1


def strip_text(text):
    masked = blank_comments(text)
    cuts = []
    for token in PAREN_CALLS:
        start = 0
        while True:
            j = masked.find(token, start)
            if j < 0:
                break
            end = match_paren(text, j + len(token) - 1)
            if end < 0:
                start = j + 1
                continue
            cuts.append((j, end + 1))
            start = end + 1
    replaced = []
    for token in ('GlassEffectContainer(', 'GlassEffectContainer {'):
        start = 0
        while True:
            j = masked.find(token, start)
            if j < 0:
                break
            brace = masked.find('{', j)
            end = match_brace(text, brace) if brace >= 0 else -1
            if end < 0:
                start = j + 1
                continue
            replaced.append((j, brace, end))
            start = end + 1
    if not cuts and not replaced:
        return text, 0
    keep = []
    last = 0
    events = [(c[0], c[1], None) for c in cuts] + [(r[0], r[2] + 1, r) for r in replaced]
    events.sort(key=lambda e: e[0])
    count = 0
    for start, stop, rep in events:
        if start < last:
            continue
        keep.append(text[last:start])
        if rep is not None:
            keep.append('Group')
            keep.append(text[rep[1] + 1:rep[2]])
        last = stop
        count += 1
    keep.append(text[last:])
    return ''.join(keep), count


def main():
    root = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else 'upstream')
    total = 0
    files = 0
    for path in sorted(root.rglob('*.swift')):
        if '.build' in str(path):
            continue
        try:
            text = path.read_text(encoding='utf-8')
        except UnicodeDecodeError:
            continue
        new, n = strip_text(text)
        if n:
            path.write_text(new, encoding='utf-8')
            total += n
            files += 1
            print('  %s: %d' % (path.name, n))
    print('stripped %d edits in %d files' % (total, files))


if __name__ == '__main__':
    main()

#!/usr/bin/env python3
"""언어별 문구 대조 — 같은 키의 문구를 언어마다 나란히 놓고, 어긋났을 만한 곳을 표시한다.

    scan.py langs <문구 폴더·파일 ...> [--key room.lost] [--before <고치기 전 폴더>] [--all] [--json]

- 읽는 것: 메시지 파일(.json · .ts · .js). 언어는 파일 이름(ko.ts)이나 폴더 이름(messages/ko/common.json)으로 안다.
- 표시하는 것은 「볼 곳」이다. 뜻이 같은지는 화면이 실제로 하는 일을 확인하며 사람이나 에이전트가 읽어 판단한다.
  어느 언어도 정답으로 두지 않는다.
- 종료 코드: 0 = 표시한 곳 없음(뜻이 같다는 판정이 아니다) · 1 = 볼 곳 있음 · 2 = 대조하지 못함.
"""
import argparse
import collections
import json
import os
import re
import sys

CODES = set('af am ar az be bg bn bs ca cs cy da de el en es et eu fa fi fil fr ga gl gu he hi hr hu hy id is it ja '
            'ka kk km kn ko ky lo lt lv mk ml mn mr ms my nb ne nl no pa pl pt ro ru si sk sl sq sr sv sw ta te th '
            'tl tr uk ur uz vi zh zu'.split())
EXT = ('.json', '.ts', '.js', '.mjs')
SKIP = {'node_modules', '.git', '.next', 'dist', 'build', '__pycache__'}
IDENT = re.compile(r'[A-Za-z_$][\w$]*')


def lang_code(name):
    m = re.fullmatch(r'([a-z]{2,3})(?:[-_]([A-Za-z]{2,4}|\d{3}))?', name)
    return name.replace('_', '-') if m and m.group(1) in CODES else None


# ── 코드에서 객체 리터럴 읽기. 프로젝트 코드를 실행하지 않는다 ──

def skip_string(s, i):
    """따옴표·백틱으로 시작하는 문자열의 다음 위치. 백틱 안의 ${ } 도 건너뛴다."""
    q, i = s[i], i + 1
    while i < len(s):
        if s[i] == '\\':
            i += 2
        elif s[i] == q:
            return i + 1
        elif q == '`' and s.startswith('${', i):
            i = skip_group(s, i + 1)
        else:
            i += 1
    raise ValueError('닫히지 않은 문자열')


def skip_blank(s, i):
    while i < len(s):
        if s[i].isspace():
            i += 1
        elif s.startswith('//', i):
            i = s.find('\n', i)
            if i < 0:
                return len(s)
        elif s.startswith('/*', i):
            i = s.index('*/', i) + 2
        else:
            break
    return i


def skip_group(s, i):
    """여는 괄호의 짝 다음 위치."""
    depth = 0
    while i < len(s):
        i = skip_blank(s, i)
        if i >= len(s):
            break
        if s[i] in '"\'`':
            i = skip_string(s, i)
            continue
        if s[i] in '([{':
            depth += 1
        elif s[i] in ')]}':
            depth -= 1
            if not depth:
                return i + 1
        i += 1
    raise ValueError('닫히지 않은 괄호')


def skip_value(s, i):
    while i < len(s):
        i = skip_blank(s, i)
        if i >= len(s) or s[i] in ',}':
            return i
        if s[i] in '"\'`':
            i = skip_string(s, i)
        elif s[i] in '([{':
            i = skip_group(s, i)
        else:
            i += 1
    return i


ESCAPES = {'n': '\n', 't': '\t', 'r': '\r'}


def literal(raw):
    """문자열 하나면 그 글을, 함수나 식이면 코드 그대로 돌려준다."""
    raw = raw.strip()
    if raw and raw[0] in '"\'`' and skip_string(raw, 0) == len(raw):
        return re.sub(r'\\(?:u([0-9a-fA-F]{4})|(.))',
                      lambda m: chr(int(m.group(1), 16)) if m.group(1) else ESCAPES.get(m.group(2), m.group(2)),
                      raw[1:-1], flags=re.S)
    return raw


def read_object(s, i, path, out):
    """{ 의 위치에서 읽어 키 경로마다 글을 담고 다음 위치를 돌려준다."""
    i += 1
    while True:
        i = skip_blank(s, i)
        if s[i] == '}':
            return i + 1
        if s[i] == ',':
            i += 1
            continue
        if s[i] in '"\'':
            end = skip_string(s, i)
            key = literal(s[i:end])
        else:
            m = IDENT.match(s, i) or re.compile(r'\d+').match(s, i)
            if not m:                       # ...spread, [계산된 키]
                i = skip_value(s, i)
                continue
            key, end = m.group(0), m.end()
        i = skip_blank(s, end)
        if s[i] != ':':                     # 축약 속성, 메서드
            i = skip_value(s, i)
            continue
        i = skip_blank(s, i + 1)
        here = f'{path}.{key}' if path else key
        if s[i] == '{':
            i = read_object(s, i, here, out)
            i = skip_value(s, i)            # as const 등
        else:
            end = skip_value(s, i)
            raw = s[i:end]
            if re.search(r'["\'`]|=>', raw):
                out[here] = literal(raw)
            i = end


def read_catalog(path):
    """메시지 파일 → {키 경로: 글}. 읽을 수 없으면 ValueError."""
    with open(path, encoding='utf-8') as f:
        s = f.read()
    out = {}
    if path.lower().endswith('.json'):
        def flat(o, p):
            if isinstance(o, dict):
                for k, v in o.items():
                    flat(v, f'{p}.{k}' if p else k)
            elif isinstance(o, list):
                for k, v in enumerate(o):
                    flat(v, f'{p}.{k}')
            elif isinstance(o, str):
                out[p] = o
        flat(json.loads(s), '')
        return out
    m = re.search(r'(?:export\s+default|(?:export\s+)?const\s+[\w$]+\s*(?::[^={]+)?=)\s*(?=\{)', s)
    if not m:
        raise ValueError('문구 객체를 찾지 못함')
    try:
        read_object(s, m.end(), '', out)
    except IndexError:
        raise ValueError('문구 객체를 끝까지 읽지 못함') from None
    return out


def collect(paths):
    """→ ({언어: {키: 글}}, [(못 읽은 파일, 이유)])"""
    files, bad = [], []
    for p in paths:
        if os.path.isdir(p):
            for root, dirs, names in os.walk(p):
                dirs[:] = sorted(d for d in dirs if d not in SKIP)
                files += [(os.path.join(root, n), p, False) for n in sorted(names) if n.lower().endswith(EXT)]
        else:
            files.append((p, os.path.dirname(p), True))
    langs = collections.defaultdict(dict)
    for path, base, explicit in files:
        rel = os.path.splitext(os.path.relpath(path, base or '.'))[0].split(os.sep)
        at = next((k for k in range(len(rel) - 1, -1, -1) if lang_code(rel[k])), None)
        if at is None:
            # 폴더 자체가 한 언어일 때(messages/ko)는 그 폴더 이름을 본다
            if explicit:
                bad.append((path, '파일·폴더 이름에서 언어를 알 수 없음'))
            continue
        # 언어 폴더 아래의 파일 이름은 키 앞에 붙인다. 언어가 파일 이름이면 붙이지 않는다
        prefix = '.'.join(rel[at + 1:])
        try:
            cat = read_catalog(path)
        except (OSError, ValueError) as e:
            bad.append((path, str(e)))
            continue
        for k, v in cat.items():
            langs[lang_code(rel[at])][f'{prefix}.{k}' if prefix else k] = v
    return dict(langs), bad


# ── 어긋났을 만한 곳 ──

def plain(v):
    return not re.search(r'=>|^\s*(?:\(|function\b)', v)


def digits(v):
    v = re.sub(r'\$\{[^}]*\}|\{[^}]*\}', ' ', v)
    return tuple(sorted(str(int(d)) for d in re.findall(r'\d+', v)))


def slots(v):
    return tuple(sorted(set(re.findall(r'(?<!\$)\{\s*(\w+)', v))))


def shared_text(langs):
    """한 언어는 A와 B를 같은 글로, 다른 언어는 A와 C를 같은 글로 쓴 곳. A의 뜻을 언어마다 다르게 본 것일 수 있다."""
    twins = collections.defaultdict(dict)
    for lang, cat in langs.items():
        by_text = collections.defaultdict(set)
        for k, v in cat.items():
            if plain(v) and v.strip():
                by_text[v.strip()].add(k)
        for keys in by_text.values():
            for k in keys:
                if len(keys) > 1:
                    twins[k][lang] = keys - {k}
    out = {}
    for k, by_lang in twins.items():
        groups = collections.defaultdict(list)
        for lang in sorted(by_lang):
            groups[tuple(sorted(by_lang[lang]))].append(lang)
        g = list(groups.items())
        if any(not set(a) & set(b) for n, (a, _) in enumerate(g) for b, _ in g[n + 1:]):
            out[k] = ' / '.join(f'{"·".join(ls)}는 {", ".join(ks)}와 같은 글' for ks, ls in sorted(g))
    return out


def find(langs, before=None):
    """→ [(종류, 키, 설명)]"""
    keys = sorted(set().union(*langs.values()))
    out = []
    if before:
        for k in keys:
            have = [l for l in sorted(langs) if k in langs[l]]
            changed = [l for l in have if l in before and before[l].get(k) != langs[l][k]]
            left = [l for l in have if l not in changed]
            if changed and left:
                out.append(('고친 언어와 안 고친 언어', k, f'고침 {"·".join(changed)} / 그대로 {"·".join(left)}'))
    for k, note in sorted(shared_text(langs).items()):
        out.append(('같은 글로 묶인 키가 다름', k, note))
    for k in keys:
        vals = {l: c[k] for l, c in langs.items() if k in c}
        for name, fn in (('숫자가 다름', digits), ('들어갈 값이 다름', slots)):
            if fn is slots and not all(plain(v) for v in vals.values()):
                continue
            groups = collections.defaultdict(list)
            for l in sorted(vals):
                groups[fn(vals[l])].append(l)
            if len(groups) > 1:
                out.append((name, k, ' / '.join(f'{"·".join(ls)}: {", ".join(g) or "없음"}' for g, ls in groups.items())))
    return out


def main(argv):
    ap = argparse.ArgumentParser(prog='scan.py langs', description='언어별 문구 대조')
    ap.add_argument('paths', nargs='+')
    ap.add_argument('--key', help='이 키(앞부분)만. 쉼표로 여럿')
    ap.add_argument('--before', help='고치기 전 문구 폴더. 한 언어만 고친 키를 찾는다')
    ap.add_argument('--all', action='store_true', help='표시한 곳 말고도 모든 키를 나란히 낸다')
    ap.add_argument('--json', action='store_true')
    args = ap.parse_args(argv)
    langs, bad = collect(args.paths)
    before = None
    if args.before:
        before, bad_before = collect([args.before])
        bad += bad_before
        if not before:
            bad.append((args.before, '고치기 전 문구를 찾지 못함'))
    for p, why in bad:
        print(f'대조 못 함: {p} ({why})', file=sys.stderr)
    if len(langs) < 2:
        print(f'두 언어 이상이 있어야 대조한다. 찾은 언어: {", ".join(sorted(langs)) or "없음"}', file=sys.stderr)
        return 2
    want = args.key.split(',') if args.key else None

    def wanted(k):
        return not want or any(k == w or k.startswith(w + '.') for w in want)

    found = [f for f in find(langs, before) if wanted(f[1])]
    keys = sorted(k for k in set().union(*langs.values()) if wanted(k))
    if want and not keys:
        print(f'없는 키: {args.key}', file=sys.stderr)
        return 2
    missing = {l: [k for k in keys if k not in c] for l, c in sorted(langs.items())}
    show = keys if args.all or want else sorted({k for _, k, _ in found})
    if args.json:
        print(json.dumps({'langs': sorted(langs), 'keys': len(keys),
                          'found': [{'kind': a, 'key': k, 'note': n} for a, k, n in found],
                          'missing': missing,
                          'texts': {k: {l: c[k] for l, c in sorted(langs.items()) if k in c} for k in show},
                          'unread': [{'path': p, 'reason': r} for p, r in bad]}, ensure_ascii=False, indent=1))
    else:
        notes = collections.defaultdict(list)
        for kind, k, n in found:
            notes[k].append(f'{kind}: {n}')
        for k in show:
            print(f'\n{k}')
            for n in notes[k]:
                print(f'  🟡 {n}')
            for l, c in sorted(langs.items()):
                if k in c:
                    print(f'  {l:<7} ' + re.sub(r'\s+', ' ', c[k]))
        print(f'\n언어 {len(langs)}개({", ".join(sorted(langs))}) · 키 {len(keys)}개 · 볼 곳 {len({k for _, k, _ in found})}개')
        for l, ks in missing.items():
            if ks:
                print(f'  {l}: 없는 키 {len(ks)}개(화면에는 다른 언어로 나올 수 있음). 예: {", ".join(ks[:3])}')
        print('뜻이 같은지는 판정하지 않았다. 화면이 실제로 하는 일을 확인하며 읽는다.')
    return 2 if bad else 1 if found else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))

"""Bounded, lossless comparison of stored Markdown. No model or network calls."""
from difflib import SequenceMatcher


def compare_text(before: str, after: str):
    left, right = before.splitlines(keepends=True), after.splitlines(keepends=True)
    # Bound quadratic matching work; large documents retain an exact coarse diff.
    detailed = max(len(left), len(right)) <= 1000 and len(left)*len(right) <= 250_000
    if detailed:
        codes = SequenceMatcher(None, left, right, autojunk=False).get_opcodes()
    else:
        start = 0
        while start < min(len(left), len(right)) and left[start] == right[start]:
            start += 1
        a, b = len(left), len(right)
        while a > start and b > start and left[a-1] == right[b-1]:
            a, b = a-1, b-1
        codes = []
        if start:
            codes.append(('equal', 0, start, 0, start))
        if a > start or b > start:
            tag = 'replace' if a > start and b > start else 'delete' if a > start else 'insert'
            codes.append((tag, start, a, start, b))
        if a < len(left):
            codes.append(('equal', a, len(left), b, len(right)))
    blocks = [{'id': i, 'kind': tag, 'before_line': a+1, 'after_line': c+1,
               'before': ''.join(left[a:b]), 'after': ''.join(right[c:d])}
              for i, (tag, a, b, c, d) in enumerate(codes)]
    return {'detailed': detailed, 'blocks': blocks}


def metadata(version):
    return {'version': version.version_no, 'title': version.title,
            'summary': version.details.get('summary') or '',
            'tags': version.details.get('tags') or [],
            'status': version.details.get('status') or 'draft'}

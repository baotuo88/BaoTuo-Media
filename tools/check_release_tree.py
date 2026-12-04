"""Offline candidate-tree check. Print categories and filenames, never matching values."""
import os
from pathlib import Path
import re
import subprocess


ROOT = Path(__file__).resolve().parents[1]
PATTERNS = {
    'provider token': rb'\b(?:sk-[A-Za-z0-9_-]{24,}|gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{30,}|AKIA[A-Z0-9]{16})\b',
    'literal database credential': rb'postgres(?:ql)?(?:\+asyncpg)?://[^/:\s]+:[A-Za-z0-9_!%.-]+@',
    'session value': rb'bt_session=[A-Za-z0-9_-]{43}\b',
    'literal encryption key': rb'''(?:APP_SECRET_KEY|BT_BACKUP_KEY)\s*[=:]\s*["']?[a-fA-F0-9]{64}\b''',
}
BLOCKED_SUFFIXES = {'.pem','.key','.p12','.pfx','.log','.dump','.bak','.enc','.zip','.tgz','.tar','.gz','.sqlite','.sqlite3','.png','.webp','.jpeg','.jpg'}


def main():
    raw = subprocess.check_output(['git','ls-files','-z','--cached','--others','--exclude-standard'], cwd=ROOT)
    paths = [Path(os.fsdecode(p)) for p in raw.split(b'\0') if p]
    findings = []
    for rel in paths:
        p = ROOT / rel
        if p.is_symlink() or not p.is_file():
            findings.append((rel, 'unexpected file type')); continue
        if ((p.name.startswith('.env') and p.name != '.env.example') or p.suffix.lower() in BLOCKED_SUFFIXES
                or {'backups','data','.test-runs','node_modules','.venv','dist'} & set(rel.parts)):
            findings.append((rel, 'review non-source file')); continue
        data = p.read_bytes()
        for reason, pattern in PATTERNS.items():
            if re.search(pattern, data): findings.append((rel, reason))
    for path, reason in findings: print(f'{reason}: {path}')
    print(f'{len(paths)} candidate files; {len(findings)} findings (working tree, not history)')
    return int(bool(findings))


if __name__ == '__main__':
    raise SystemExit(main())

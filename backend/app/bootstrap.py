"""Managed-install secrets. No secret values are written to container logs."""
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import stat
import sys


FILES = {
    'app': ('db_password', 'app_key', 'install_code'),
    'db': ('db_password',),
    'ops': ('db_password', 'app_key', 'backup_key', 'drill_password'),
    'drill': ('drill_password',),
}


def read_secret(path: Path) -> str:
    info = path.lstat()
    if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size != 64
            or (os.name == 'posix' and stat.S_IMODE(info.st_mode) & 0o077)):
        raise RuntimeError('Unsafe managed secret file; restore the matching secret volume')
    value = path.read_text('ascii')
    if not re.fullmatch('[a-f0-9]{64}', value):
        raise RuntimeError('Invalid managed secret; restore the matching secret volume')
    return value


def provision(root: Path, data_roots: list[Path]) -> None:
    """Only populate empty volumes. A partial install fails closed, never rotates keys."""
    roots = [root / part for part in FILES]
    if any(p.is_symlink() or not p.is_dir() for p in [*roots, *data_roots]):
        raise RuntimeError('Expected mounted directories')
    marker = root / 'app' / 'manifest.json'
    if marker.exists():
        if marker.is_symlink():
            raise RuntimeError('Unsafe installation marker')
        expected = json.loads(marker.read_text('utf-8'))
        actual = {f'{part}/{name}': hashlib.sha256(read_secret(root/part/name).encode()).hexdigest()
                  for part, names in FILES.items() for name in names}
        if expected != actual:
            raise RuntimeError('Secret volumes do not match; restore the original set')
        if not (data_roots[2] / 'audit.jsonl').is_file():
            raise RuntimeError('Backup audit file missing; restore the backup volume')
        return
    if any(any(p.iterdir()) for p in [*roots, *data_roots]):
        raise RuntimeError('Refusing initialization over existing or partial data; restore matching volumes')
    values = {name: secrets.token_hex(32) for names in FILES.values() for name in names}
    manifest = {}
    for part, names in FILES.items():
        folder = root / part
        folder.chmod(0o700)
        if os.name == 'posix':
            os.chown(folder, 10001 if part in ('app', 'ops') else 0, 10001 if part in ('app', 'ops') else 0)
        for name in names:
            path = folder / name
            with path.open('x', encoding='ascii') as out:
                out.write(values[name]); out.flush(); os.fsync(out.fileno())
            path.chmod(0o400)
            if os.name == 'posix' and part in ('app', 'ops'):
                os.chown(path, 10001, 10001)
            manifest[f'{part}/{name}'] = hashlib.sha256(values[name].encode()).hexdigest()
    # Only initialize the empty mount roots, never recursively alter existing files.
    for folder in data_roots[1:]:
        folder.chmod(0o700)
        if os.name == 'posix':
            os.chown(folder, 10001, 10001)
    audit = data_roots[2] / 'audit.jsonl'
    audit.touch(mode=0o600, exist_ok=False)
    if os.name == 'posix':
        os.chown(audit, 10001, 10001)
    with marker.open('x', encoding='utf-8') as out:
        json.dump(manifest, out); out.flush(); os.fsync(out.fileno())
    marker.chmod(0o400)
    if os.name == 'posix':
        os.chown(marker, 10001, 10001)


def load_environment() -> None:
    root = os.getenv('BT_MANAGED_SECRETS')
    if not root:
        return
    folder = Path(root)
    password = read_secret(folder / 'db_password')
    os.environ['DATABASE_URL'] = f'postgresql+asyncpg://baotuo:{password}@db:5432/baotuo_media'
    os.environ['APP_SECRET_KEY'] = read_secret(folder / 'app_key')
    if os.getenv('BT_MANAGED_ROLE') == 'ops':
        os.environ['BT_BACKUP_KEY'] = read_secret(folder / 'backup_key')
        drill = read_secret(folder / 'drill_password')
        os.environ['BT_RESTORE_ADMIN_URL'] = f'postgresql+asyncpg://drill:{drill}@drill-db:5432/postgres'


async def installation_code() -> None:
    from sqlalchemy import select
    from app.core.config import Settings
    from app.db.session import Database
    from app.models import AppSetting, AppUser
    db = Database(Settings.from_env())
    try:
        async with db.sessions() as session:
            if await session.scalar(select(AppUser.id).limit(1)) or await session.get(AppSetting, 'installation.completed'):
                raise RuntimeError('Administrator already initialized; installation is closed')
        # Explicit interactive command only. Never invoked by a container entrypoint.
        print(read_secret(Path(os.environ['BT_MANAGED_SECRETS']) / 'install_code'))
    finally:
        await db.engine.dispose()


def main() -> None:
    import asyncio
    os.umask(0o077)
    try:
        command = sys.argv[1]
        if command == 'init':
            provision(Path('/secrets'), [Path(p) for p in ('/state/postgres', '/state/media', '/state/backups', '/state/drills')])
            print('Managed volumes ready; retrieve the installation code with the documented terminal command.')
        elif command == 'install-code':
            if not sys.stdin.isatty() or not sys.stdout.isatty():
                raise RuntimeError('Installation code requires an interactive terminal')
            asyncio.run(installation_code())
        elif command == 'run':
            load_environment()
            os.execvp(sys.argv[2], sys.argv[2:])
        else:
            raise RuntimeError('Unknown bootstrap command')
    except Exception:
        sys.exit('Managed initialization failed. Check mounted volumes and matching secrets; no values have been printed.')


if __name__ == '__main__':
    main()

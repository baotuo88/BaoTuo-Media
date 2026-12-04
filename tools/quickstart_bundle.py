"""Build a single, revision-pinned docker-compose.yml deployment file."""
import argparse
from pathlib import Path
import re


def build(revision: str, destination: Path) -> None:
    if not re.fullmatch('[0-9a-f]{40}', revision):
        raise ValueError('Expected full commit SHA')
    destination.mkdir(parents=True, exist_ok=False)
    root=Path(__file__).resolve().parents[1]
    source=(root/'docker-compose.yml').read_text('utf-8')
    pattern=r'(ghcr\.io/baotuo88/baotuo-media-(?:app|web|maintenance)):(?:stable|sha-[0-9a-f]{40})\b'
    source,count=re.subn(pattern,lambda match:match[1]+':sha-'+revision,source)
    if count!=3:
        raise ValueError('Expected three application image references')
    # Pinned maintenance shares the bundle revision and works with cached images.
    source=source.replace('    pull_policy: always\n', '    pull_policy: missing\n')
    # Downloaded files already carry the revision and need no checkout commands.
    source=source[source.index('x-app-image:'):]
    header=('# GitHub-built images pinned to commit '+revision+'\n'
            '# Start: docker compose up -d --wait\n'
            '# Installation code: docker compose exec app python -m app.bootstrap install-code\n'
            '# Open http://localhost:8096 to create the administrator.\n')
    (destination/'docker-compose.yml').write_text(header+source,encoding='utf-8',newline='\n')


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('revision');parser.add_argument('destination',type=Path)
    args=parser.parse_args();build(args.revision,args.destination)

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
    expression='$'+'{IMAGE_TAG:?Download the version-pinned docker-compose.yml from a successful GitHub build}'
    assert source.count(expression)==3
    (destination/'docker-compose.yml').write_text(source.replace(expression,'sha-'+revision),encoding='utf-8',newline='\n')


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('revision');parser.add_argument('destination',type=Path)
    args=parser.parse_args();build(args.revision,args.destination)

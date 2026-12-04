"""Promote one verified revision. CI serializes this job across all main runs.

Registry tags cannot change atomically across repositories. Resolve all sources
before writing, and restore previous digests if a promotion or check fails.
"""
import argparse
import re
import subprocess


IMAGES = tuple(f'ghcr.io/baotuo88/baotuo-media-{part}'
               for part in ('app', 'web', 'maintenance'))


def command(*args):
    return subprocess.run(args, check=True, capture_output=True, text=True).stdout


def digest(reference, *, optional=False):
    try:
        output = command('docker', 'buildx', 'imagetools', 'inspect', reference)
    except subprocess.CalledProcessError as exc:
        # Authentication and network errors must not be mistaken for a first release.
        if optional and re.search(r'(?i)manifest unknown|not found', exc.stderr or ''):
            return None
        raise
    match = re.search(r'^Digest:\s+(sha256:[0-9a-f]{64})\s*$', output, re.MULTILINE)
    if not match:
        raise RuntimeError(f'Missing manifest digest: {reference}')
    return match[1]


def tag(image, target):
    command('docker', 'buildx', 'imagetools', 'create',
            '--tag', image + ':stable', image + '@' + target)


def promote(revision):
    if not re.fullmatch('[0-9a-f]{40}', revision):
        raise ValueError('Expected full commit SHA')
    # A slow older build or rerun must never move stable behind current main.
    head = command('git', 'ls-remote', 'origin', 'refs/heads/main').split()
    if not head:
        raise RuntimeError('Cannot resolve main')
    if head[0] != revision:
        print('Skipped stable promotion: main has advanced.')
        return
    sources = {image: digest(image + ':sha-' + revision) for image in IMAGES}
    previous = {image: digest(image + ':stable', optional=True) for image in IMAGES}
    touched = []
    try:
        for image in IMAGES:
            # A request can succeed at the registry even if the client loses its response.
            touched.append(image)
            tag(image, sources[image])
        for image in IMAGES:
            if digest(image + ':stable') != sources[image]:
                raise RuntimeError(f'Stable digest verification failed: {image}')
    except Exception as exc:
        unrestored = []
        for image in reversed(touched):
            if previous[image] is None:
                unrestored.append(image)
                continue
            try:
                tag(image, previous[image])
                if digest(image + ':stable') != previous[image]:
                    unrestored.append(image)
            except Exception:
                unrestored.append(image)
        if unrestored:
            raise RuntimeError('Stable release incomplete; use a pinned bundle until repaired: '
                               + ', '.join(unrestored)) from exc
        raise RuntimeError('Stable promotion failed; previous stable digests restored.') from exc
    print('Stable now points to ' + revision)
    for image in IMAGES:
        print(image + '@' + sources[image])


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('revision')
    promote(parser.parse_args().revision)

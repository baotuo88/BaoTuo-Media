"""Private, authenticated bundles. Archive member names never select arbitrary paths."""
import hashlib
import hmac
import json
import os
import re
import stat
import tarfile
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

from app.services.image_store import KEY

ID=re.compile(r'bt-[0-9a-f]{32}\Z')
CHUNK=1024*1024
PAYLOAD=('database.dump.enc','media.tar.enc','application-version.txt','migration-version.txt')
CONTENTS={*PAYLOAD,'manifest.json','checksums.sha256','manifest.hmac'}


class Fault(Exception):
    """Safe operator-facing error code, never a DSN, credential, or document."""


def require(ok,code):
    if not ok: raise Fault(code)


def utc(): return datetime.now(timezone.utc).isoformat()


def private(path,create=False):
    p=Path(path).absolute()
    require(p==p.resolve() and p!=Path(p.anchor),'unsafe_path')
    if create: p.mkdir(mode=0o700,parents=True,exist_ok=True)
    require(p.is_dir(),'directory_missing')
    if os.name=='posix': require(p.stat().st_uid==os.geteuid() and not (p.stat().st_mode&0o077),'private_directory_required')
    return p


def distinct(a,b):
    require(not a.is_relative_to(b) and not b.is_relative_to(a),'overlapping_roots')


def regular(p):
    require(p==p.resolve() and p.is_file() and stat.S_ISREG(p.stat().st_mode) and p.stat().st_nlink==1,'unsafe_file')
    return p


def digest(p):
    with regular(p).open('rb') as f: return hashlib.file_digest(f,'sha256').hexdigest()


def small(p,limit):
    require(regular(p).stat().st_size<=limit,'metadata_limit'); return p.read_bytes()


def key(label):
    value=os.getenv('BT_BACKUP_KEY',''); require(re.fullmatch('[0-9a-fA-F]{64}',value),'backup_key_required')
    return hmac.digest(bytes.fromhex(value),b'baotuo-backup-v1/'+label.encode(),'sha256')


def crypt(src,dst,context,decrypt=False):
    # GCM authenticates the artifact identity as well as its streamed bytes.
    with regular(src).open('rb') as f, dst.open('xb') as out:
        if decrypt:
            require(src.stat().st_size>=28,'ciphertext_invalid'); nonce=f.read(12); f.seek(-16,2); tag=f.read(); f.seek(12)
            n=src.stat().st_size-28; engine=Cipher(algorithms.AES(key(context)),modes.GCM(nonce,tag)).decryptor()
        else:
            nonce=os.urandom(12); out.write(nonce); n=src.stat().st_size; engine=Cipher(algorithms.AES(key(context)),modes.GCM(nonce)).encryptor()
        engine.authenticate_additional_data(context.encode())
        while n:
            part=f.read(min(n,CHUNK)); require(part,'short_file'); n-=len(part); out.write(engine.update(part))
        out.write(engine.finalize())
        if not decrypt: out.write(engine.tag)


def signed(folder,m):
    raw=json.dumps(m,ensure_ascii=True,sort_keys=True,separators=(',',':')).encode(); (folder/'manifest.json').write_bytes(raw)
    (folder/'manifest.hmac').write_text(hmac.new(key('manifest'),raw,'sha256').hexdigest(),encoding='ascii')
    (folder/'checksums.sha256').write_bytes(lines(m))


def lines(m): return ''.join(f'{m["hashes"][n]}  {n}\n' for n in PAYLOAD).encode()


def verify(folder,id):
    require(ID.fullmatch(id),'invalid_backup_id'); private(folder)
    require({p.name for p in folder.iterdir()}==CONTENTS,'unexpected_backup_contents')
    if os.name=='posix':
        for name in CONTENTS:
            st=regular(folder/name).stat()
            require(st.st_uid==os.geteuid() and not st.st_mode&0o077,'private_file_required')
    raw=small(folder/'manifest.json',32*1024*1024)
    require(hmac.compare_digest(small(folder/'manifest.hmac',64),hmac.new(key('manifest'),raw,'sha256').hexdigest().encode()),'manifest_auth_failed')
    m=json.loads(raw); require(m['format']==1 and m['id']==id and m['result']=='verified','manifest_invalid')
    require(set(m['hashes'])==set(PAYLOAD) and small(folder/'checksums.sha256',512)==lines(m),'checksum_list_invalid')
    for n in PAYLOAD: require(digest(folder/n)==m['hashes'][n],'checksum_mismatch')
    require(all(KEY.fullmatch(n) and isinstance(size,int) and 0<=size<=32*1024**2 and re.fullmatch('[a-f0-9]{64}',sha) for n,(size,sha) in m['files'].items()),'invalid_inventory')
    require(m['file_count']==len(m['files']) and m['total_bytes']==sum(v[0] for v in m['files'].values()),'invalid_inventory')
    return m


def unpack(src,inventory,dest=None):
    seen=set()
    with tarfile.open(src,'r|') as tar:
        for member in tar:
            n=member.name
            require(KEY.fullmatch(n) and n in inventory and n not in seen and member.type==tarfile.REGTYPE and not member.pax_headers and not member.sparse,'unsafe_member')
            size,sha=inventory[n]; require(member.size==size,'member_size'); seen.add(n); h=hashlib.sha256()
            out=None
            try:
                if dest:
                    p=dest/n; require(p.resolve()==p and p.is_relative_to(dest),'unsafe_member'); p.parent.mkdir(mode=0o700,exist_ok=True); out=p.open('xb')
                with tar.extractfile(member) as f:
                    while part:=f.read(CHUNK):
                        h.update(part)
                        if out: out.write(part)
                require(h.hexdigest()==sha,'member_hash')
            finally:
                if out: out.close()
    require(seen==inventory.keys(),'missing_member')


@contextmanager
def exclusive(root):
    # OS releases the lock even if the process crashes. Never delete the lock file.
    f=root/'.operations.lock'; require(f.resolve()==f,'unsafe_path')
    with f.open('a+b') as handle:
        try:
            if os.name=='nt':
                import msvcrt
                handle.seek(0); msvcrt.locking(handle.fileno(),msvcrt.LK_NBLCK,1)
            else:
                import fcntl
                fcntl.flock(handle,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except OSError: raise Fault('backup_in_use') from None
        yield

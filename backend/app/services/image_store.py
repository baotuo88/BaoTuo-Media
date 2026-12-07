import hashlib
import io
import os
import re
import shutil
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol
from uuid import UUID

from PIL import Image, ImageOps, UnidentifiedImageError

from app.services.provider_keys import AIError

KEY = re.compile(r'(original|generated|thumb)/[a-f0-9]{32}\.(png|jpeg|webp)\Z')
MIMES = {'PNG':'image/png','JPEG':'image/jpeg','WEBP':'image/webp'}


@dataclass
class Picture:
    original: bytes
    thumb: bytes
    fmt: str
    width: int
    height: int
    digest: str


def decode(data: bytes, mime: str):
    try:
        with Image.open(io.BytesIO(data),formats=list(MIMES)) as image:
            fmt=image.format
            if MIMES[fmt]!=mime or image.width*image.height>8_000_000 or getattr(image,'n_frames',1)!=1:
                raise ValueError()
            image.verify()
        with Image.open(io.BytesIO(data),formats=[fmt]) as image:
            image.load()
            thumb=ImageOps.exif_transpose(image).convert('RGB'); thumb.thumbnail((320,320))
            out=io.BytesIO(); thumb.save(out,'JPEG',quality=78)
            return Picture(data,out.getvalue(),fmt.lower(),image.width,image.height,hashlib.sha256(data).hexdigest())
    except (OSError,ValueError,SyntaxError,Image.DecompressionBombError,UnidentifiedImageError):
        raise AIError('invalid_image','图片类型、内容或尺寸无效；仅支持静态 PNG、JPEG、WebP。',422) from None


class ImageStorage(Protocol):
    upload_limit:int
    quota:int
    warn:int
    days:int
    def validate_key(self,key:str) -> None: ...
    def check_space(self,n:int) -> None: ...
    def put(self, key:str, data:bytes) -> None: ...
    def read(self,key:str, digest:str|None) -> bytes: ...
    def remove(self,key:str) -> None: ...
    def inventory(self) -> dict[str,int]: ...


class LocalImages:
    def __init__(self):
        self.root=Path(os.getenv('MEDIA_ROOT','data/media')).resolve()
        self.upload_limit=int(os.getenv('MEDIA_UPLOAD_MIB','8'))*1024**2
        self.quota=int(os.getenv('MEDIA_QUOTA_MIB','1024'))*1024**2
        self.warn=int(os.getenv('MEDIA_WARN_PERCENT','80'))
        self.days=int(os.getenv('MEDIA_RETAIN_DAYS','30'))
        if not (0<self.upload_limit<=32*1024**2 and self.quota>0 and 1<=self.warn<=100 and self.days>=1):
            raise ValueError('Invalid media limits')

    def path(self,key):
        if not KEY.fullmatch(key):
            raise AIError('unmanaged_path','不受管理的素材路径。',409)
        path=self.root/key
        if path.resolve()!=path or not path.is_relative_to(self.root):
            raise AIError('unsafe_path','拒绝链接或越界路径。',409)
        return path

    def put(self,key,data):
        path=self.path(key); path.parent.mkdir(parents=True,exist_ok=True)
        # Publish only a fully written file, preserving exclusive/non-overwrite semantics.
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(dir=path.parent, prefix='.image-', delete=False) as f:
                temporary = Path(f.name)
                f.write(data)
                f.flush()
                os.fsync(f.fileno())
            os.link(temporary, path)
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)

    def validate_key(self,key):
        self.path(key)

    def read(self,key,digest):
        path=self.path(key)
        if not path.is_file(): raise AIError('file_missing','素材文件不存在。',404)
        if path.stat().st_size>32*1024**2: raise AIError('file_invalid','文件大小异常。',409)
        data=path.read_bytes()
        if digest and hashlib.sha256(data).hexdigest()!=digest: raise AIError('hash_mismatch','文件哈希校验失败。',409)
        return data

    def remove(self,key):
        self.path(key).unlink(missing_ok=True)

    def inventory(self):
        files={}
        for folder in ('original','generated','thumb'):
            directory=self.root/folder
            if not directory.exists() or directory.resolve()!=directory: continue
            for f in directory.iterdir():
                if f.is_file() and not f.is_symlink(): files[folder+'/'+f.name]=f.stat().st_size
        return files

    def check_space(self,n):
        self.root.mkdir(parents=True,exist_ok=True)
        if sum(self.inventory().values())+n>self.quota or shutil.disk_usage(self.root).free<n+16*1024**2:
            raise AIError('media_quota','素材配额或磁盘空间不足。',409)


def keys(id:UUID,fmt,generated):
    return f'{"generated" if generated else "original"}/{id.hex}.{fmt}',f'thumb/{id.hex}.jpeg'

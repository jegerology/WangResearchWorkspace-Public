"""Verify cataloged original bytes on the same descriptor used for streaming."""
import hashlib
import os
import stat
from pathlib import Path
from contextlib import contextmanager

def identity(s):
    return (s.st_dev,s.st_ino,s.st_size,s.st_mtime_ns,s.st_ctime_ns)

def ordinary(s):
    return (stat.S_ISREG(s.st_mode) and not
            getattr(s,'st_file_attributes',0)&getattr(stat,'FILE_ATTRIBUTE_REPARSE_POINT',1024))

@contextmanager
def verified_open(path,sha,size):
    path=Path(path)
    if type(sha) is not str or len(sha)!=64 or any(c not in '0123456789abcdef' for c in sha) or type(size) is not int or size<=0:
        raise ValueError('原件登记信息无效')
    if path.resolve()!=path:
        raise ValueError('原件路径包含链接或别名')
    before=path.lstat()
    if not ordinary(before) or before.st_size!=size:
        raise ValueError('原件长度或类型与登记不符')
    flags=os.O_RDONLY|getattr(os,'O_BINARY',0)|getattr(os,'O_NOFOLLOW',0)|getattr(os,'O_NONBLOCK',0)
    fd=os.open(path,flags)
    with os.fdopen(fd,'rb') as f:
        opened=os.fstat(f.fileno())
        if not ordinary(opened) or identity(opened)!=identity(before):
            raise ValueError('原件在打开时发生变化')
        h=hashlib.sha256();n=0
        for chunk in iter(lambda:f.read(1024*1024),b''):
            n+=len(chunk)
            if n>size:raise ValueError('原件长度变化')
            h.update(chunk)
        if (n!=size or h.hexdigest()!=sha or identity(os.fstat(f.fileno()))!=identity(opened)
                or identity(path.lstat())!=identity(opened) or path.resolve()!=path):
            raise ValueError('原件哈希或身份校验失败；未发送原件')
        f.seek(0)
        yield f

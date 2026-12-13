"""Durable, non-overwriting copy of legacy originals before database publication."""
import hashlib
import os
import re
import stat
import tempfile
from pathlib import Path
from wj_backup_target import publish_new
from wj_backup_guard import sync_directory


def checked_stat(path):
    path = Path(path)
    s = path.lstat()
    if (path.resolve() != path or not stat.S_ISREG(s.st_mode) or
            getattr(s, 'st_file_attributes', 0) & getattr(stat, 'FILE_ATTRIBUTE_REPARSE_POINT', 1024)):
        raise ValueError('旧版迁移文件路径或类型不安全')
    return s


def identity(s):
    return s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns


def verify_copy(path, sha, size, output=None):
    before = checked_stat(path)
    if before.st_size != size:
        raise ValueError('迁移原件长度不一致')
    h = hashlib.sha256()
    count = 0
    flags = os.O_RDONLY | getattr(os, 'O_BINARY', 0) | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_NONBLOCK', 0)
    with os.fdopen(os.open(path, flags), 'rb') as f:
        if identity(os.fstat(f.fileno())) != identity(before):
            raise ValueError('迁移原件打开时发生变化')
        for chunk in iter(lambda: f.read(1024 * 1024), b''):
            count += len(chunk)
            if count > size:
                raise ValueError('迁移原件长度变化')
            h.update(chunk)
            if output is not None:
                output.write(chunk)
        if (count != size or h.hexdigest() != sha or
                identity(os.fstat(f.fileno())) != identity(before) or
                identity(checked_stat(path)) != identity(before)):
            raise ValueError('迁移原件校验失败')
        if output is None and os.name == 'posix':
            os.fsync(f.fileno())


def copy_original(root, source, target, sha, size):
    root, source, target = map(Path, (root, source, target))
    if (type(sha) is not str or not re.fullmatch(r'[0-9a-f]{64}', sha) or
            type(size) is not int or size < 0 or target.name != sha or
            not target.is_relative_to(root / 'library') or target.parent.resolve() != target.parent):
        raise ValueError('迁移原件登记或目标路径无效')
    try:
        target.lstat()
    except FileNotFoundError:
        pass
    else:
        verify_copy(target, sha, size)
        sync_directory(target.parent)
        return
    # Stage outside the managed library tree: a hard exit cannot introduce a
    # malformed library member. Do not delete unknown leftovers on restart.
    with tempfile.TemporaryDirectory(dir=root, prefix='.wj-migrate-') as stage:
        staged = Path(stage) / 'original.part'
        with staged.open('xb') as output:
            verify_copy(source, sha, size, output)
            output.flush()
            os.fsync(output.fileno())
        verify_copy(staged, sha, size)
        publish_new(staged, target)
        sync_directory(target.parent)


def publish_database(staged, target):
    staged, target = map(Path, (staged, target))
    checked_stat(staged)
    if target.parent.resolve() != target.parent:
        raise ValueError('迁移数据库目标路径无效')
    with staged.open('r+b') as f:
        os.fsync(f.fileno())
    publish_new(staged, target)
    sync_directory(target.parent)

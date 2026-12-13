"""Fail-closed inventory of managed backup trees; no writes or network."""
import os
import stat
from pathlib import Path

MANAGED = ('exports', 'projects', 'library', 'settings')

def _entry(path):
    s = path.lstat()
    if (stat.S_ISLNK(s.st_mode) or
            getattr(s, 'st_file_attributes', 0) & getattr(stat, 'FILE_ATTRIBUTE_REPARSE_POINT', 1024)):
        raise ValueError('备份管理目录包含链接或重解析点；请先核查')
    if not (stat.S_ISREG(s.st_mode) or stat.S_ISDIR(s.st_mode)):
        raise ValueError('备份管理目录包含非普通文件')
    return s

def inventory(root):
    """Record file and directory identity; missing optional legacy trees are explicit."""
    root = Path(root)
    entries = {}
    stack = []
    for name in MANAGED:
        path = root / name
        try:
            s = _entry(path)
        except FileNotFoundError:
            entries[name] = None
            continue
        if not stat.S_ISDIR(s.st_mode):
            raise ValueError('备份管理目录不是目录')
        stack.append(path)
    while stack:
        path = stack.pop()
        s = _entry(path)
        rel = path.relative_to(root).as_posix()
        directory = stat.S_ISDIR(s.st_mode)
        entries[rel] = (directory, s.st_dev, s.st_ino, s.st_size,
                        s.st_mtime_ns, s.st_ctime_ns)
        if directory:
            with os.scandir(path) as children:
                stack.extend(Path(child.path) for child in children)
    return entries

def managed_files(entries):
    # OS lock state is process-local; inventory it for race detection but never
    # read or copy the open lock file into a portable backup.
    volatile = {'settings/workspace.lock'}
    return sorted(name for name, value in entries.items()
                  if value is not None and not value[0] and name not in volatile)

def confirm_inventory(root, before, manifest, file_sha):
    """Detect normal concurrent edits and omitted files before publishing a ZIP."""
    if inventory(root) != before:
        raise ValueError('备份期间管理目录已变化；请重试，旧备份未覆盖')
    for name in managed_files(before):
        record = manifest.get(name)
        if (not record or record.get('size') != before[name][3] or
                file_sha(Path(root) / name) != record.get('sha256')):
            raise ValueError('备份文件内容已变化或遗漏；旧备份未覆盖')
    if inventory(root) != before:
        raise ValueError('备份期间管理目录已变化；请重试，旧备份未覆盖')

def sync_directory(path):
    """POSIX metadata barrier; native Windows durability remains a separate gate."""
    if os.name == 'posix':
        fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)

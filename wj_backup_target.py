"""Non-destructive publication of a new verified backup archive."""
import os
from pathlib import Path


def admit_target(root, target):
    root = Path(root).resolve()
    target = Path(target).expanduser()
    # Resolve the parent, not the final component: a dangling target symlink
    # must remain visible to lstat rather than turning into its destination.
    target = target.parent.resolve() / target.name
    if target.suffix.lower() != '.zip':
        raise ValueError('备份目标必须为 ZIP 文件')
    if target.is_relative_to(root) and not target.is_relative_to(root / 'backups'):
        raise ValueError('工作区内部备份只能放在 backups 目录')
    try:
        target.lstat()
    except FileNotFoundError:
        return target
    raise FileExistsError('备份目标已存在；请选择新的文件名，旧文件未修改')


def publish_new(source, target):
    """Same-volume, no-replace publication. Unsupported filesystems fail closed."""
    if os.name == 'nt':
        # Windows os.rename refuses an existing destination.
        os.rename(source, target)
    else:
        # POSIX rename replaces existing files; link is exclusive instead.
        # Caller owns the temporary source and removes it in finally.
        os.link(source, target)

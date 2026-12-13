"""Shared admission checks for content-addressed portable workspace backups."""


def directory_parts(name, categories, file_parts):
    """Accept only the directory trees actually managed by the backup writer."""
    if type(name) is not str:
        raise ValueError('备份目录路径无效')
    if name in ('exports', 'projects', 'library'):
        return [name]
    parts = name.split('/')
    if len(parts) == 2 and parts[0] == 'library' and parts[1] in categories:
        return parts
    if len(parts) > 1 and parts[0] in ('exports', 'projects'):
        return file_parts(name)
    raise ValueError('备份包含不支持的目录')


def require_address(name, digest):
    """A self-consistent manifest cannot override a library object's SHA name."""
    if name.startswith('library/') and name.rsplit('/', 1)[-1] != digest:
        raise ValueError('内容寻址原件哈希与文件名不一致；备份或恢复已中止')

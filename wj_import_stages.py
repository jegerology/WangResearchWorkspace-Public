"""Recover only marked unpublished stages, under the caller's exclusive WorkspaceLock."""
import json
import os
import re
import stat
import uuid
from pathlib import Path

STAGE=re.compile(r'\.wj-original-[a-z0-9_]{8}')
MARKER='owner.json'
PAYLOAD='payload.part'

def plain(path,directory=False):
    s=path.lstat()
    return (stat.S_ISDIR(s.st_mode) if directory else stat.S_ISREG(s.st_mode)) and not (
        getattr(s,'st_file_attributes',0)&getattr(stat,'FILE_ATTRIBUTE_REPARSE_POINT',1024)) and path.resolve()==path

def record(stage,workspace_id):
    return {'format':'wj-unpublished-original/1','workspace_id':workspace_id,'stage':stage.name}

def mark_stage(stage,workspace_id):
    stage=Path(stage)
    if not STAGE.fullmatch(stage.name) or not plain(stage,True) or type(workspace_id) is not str or not workspace_id:
        raise ValueError('暂存目录身份无效')
    with (stage/MARKER).open('xb') as f:
        f.write(json.dumps(record(stage,workspace_id),sort_keys=True).encode())
        f.flush();os.fsync(f.fileno())
    if os.name=='posix':
        for directory in (stage,stage.parent):
            fd=os.open(directory,os.O_RDONLY|os.O_DIRECTORY)
            try:os.fsync(fd)
            finally:os.close(fd)

def recover_stages(root):
    """Move owned leftovers out of active staging, never delete or register bytes.
    Unknown, unmarked, linked, or altered directories are left alone.
    """
    root=Path(root).resolve()
    result={'quarantined':0,'unrecognized':0}
    candidates=list(root.glob('.wj-original-*'))
    if not candidates:return result
    meta=root/'settings'/'workspace.json'
    try:
        if not plain(meta) or meta.stat().st_size>65536:raise ValueError()
        workspace_id=json.loads(meta.read_text(encoding='utf-8'))['id']
        if type(workspace_id) is not str or not workspace_id:raise ValueError()
    except (OSError,ValueError,KeyError,TypeError):
        return {'quarantined':0,'unrecognized':len(candidates)}
    for stage in candidates:
        try:
            if not STAGE.fullmatch(stage.name) or not plain(stage,True):raise ValueError()
            names={p.name for p in stage.iterdir()}
            if names not in ({MARKER},{MARKER,PAYLOAD}):raise ValueError()
            marker=stage/MARKER
            if not plain(marker) or marker.stat().st_size>4096:raise ValueError()
            if json.loads(marker.read_text(encoding='utf-8'))!=record(stage,workspace_id):raise ValueError()
            if PAYLOAD in names and not plain(stage/PAYLOAD):raise ValueError()
        except (OSError,ValueError,TypeError):
            result['unrecognized']+=1
            continue
        dest=root/'logs'/'abandoned-imports'
        try:
            for directory in (dest.parent,dest):
                directory.mkdir(exist_ok=True)
                if not plain(directory,True):raise ValueError()
            target=dest/(stage.name+'-'+uuid.uuid4().hex)
            if target.exists() or target.is_symlink():raise ValueError()
            stage.rename(target)
            result['quarantined']+=1
        except (OSError,ValueError):
            result['unrecognized']+=1
    return result

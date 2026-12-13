"""Workspace schema boundary and verified pre-upgrade snapshot.

Format 13 is the directory layout; SQLite user_version is the writer epoch.
Epoch 0 predates version checks and always attempts INSERT on legacy at startup.
"""
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
import sqlite3
from uuid import uuid4

from wj_core import workspace_backup

APP_VERSION = "13.0.0-alpha.2"
UPGRADE_FROM = 0
CURRENT_SCHEMA = 1
FENCE = "wj_epoch1_legacy_insert_guard"
FENCE_SQL = """CREATE TRIGGER wj_epoch1_legacy_insert_guard
BEFORE INSERT ON legacy
BEGIN SELECT RAISE(ABORT,'Wang workspace schema 1 requires a compatible newer Wang; to downgrade, restore a verified pre-upgrade backup into a new directory'); END"""


def schema(c):
    version=c.execute('PRAGMA user_version').fetchone()[0]
    if version not in (UPGRADE_FROM,CURRENT_SCHEMA):
        raise ValueError(f'Wang 不支持工作区数据库版本 {version}；未修改工作区，请用相应版本打开。')
    if version==CURRENT_SCHEMA:
        row=c.execute("SELECT tbl_name,sql FROM sqlite_master WHERE type='trigger' AND name=?",(FENCE,)).fetchone()
        if not row or tuple(row)!=('legacy',FENCE_SQL):
            raise ValueError('工作区版本保护缺失或不匹配；请核查备份，不要继续写入。')
    return version


def preflight(db):
    db=Path(db).resolve()
    if not db.exists():return None
    if not db.is_file() or db.stat().st_size==0:raise ValueError('工作区数据库不是有效文件')
    with closing(sqlite3.connect(db.as_uri()+'?mode=ro',uri=True,timeout=15)) as c:
        return schema(c)


def install_fence(c):
    # Run as individual statements; executescript would commit before the fence.
    c.execute(FENCE_SQL)
    c.execute(f'PRAGMA user_version={CURRENT_SCHEMA}')
    if schema(c)!=CURRENT_SCHEMA:raise ValueError('工作区版本保护安装失败')


def upgrade_database(root, db):
    """Existing epoch 0 only. Older canonical snapshot is verified before writes."""
    db=Path(db).resolve()
    with closing(sqlite3.connect(db,timeout=15)) as c, c:
        c.execute('BEGIN IMMEDIATE')
        if schema(c)==CURRENT_SCHEMA:return None
        mark=datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
        target=Path(root)/'backups'/f'Before_schema_0_to_1_{mark}_{uuid4().hex[:8]}.zip'
        # SQLite read snapshot is opened on a separate connection; the immediate
        # transaction prevents another normal writer advancing this source.
        workspace_backup(root,db,target)
        install_fence(c)
    return target


def compatibility_manifest():
    return dict(layout_format=13,write_schema=CURRENT_SCHEMA,
                accepted_input_schemas=[UPGRADE_FROM,CURRENT_SCHEMA],
                pre_upgrade_verified_snapshot=True,
                downgrade="verified snapshot restored into a new independent directory",
                unfenced_baseline="epoch 0",
                older_clients_must_not_open_upgraded_workspace=True)

"""Process-local automatic backup status; never report an unverified archive as verified."""
import datetime
import sqlite3
import sys

class BackupStatus:
    def __init__(self):
        self.value={'state':'not_checked','phase':None,'path':None,'message':'本次运行尚未检查自动备份'}
    def snapshot(self):
        return dict(self.value)
    def attempt(self,store,phase,*,skip_existing=False,raise_failure=False):
        try:
            if skip_existing and any(day==datetime.date.today() for day,_ in store.daily_snapshots()):
                self.value={'state':'existing_unverified','phase':phase,'path':None,
                            'message':'今日已有备份文件；本次运行未重新校验，请按需创建新恢复点'}
                return None
            path=store.daily_backup()
        except (OSError,ValueError,sqlite3.Error) as exc:
            # Do not echo filenames, paths, or potentially sensitive exception details.
            self.value={'state':'failed','phase':phase,'path':None,
                        'message':'自动备份未完成；请检查磁盘、资料库和备份目录，旧恢复点未由本状态处理器删除',
                        'error_type':type(exc).__name__}
            if sys.stderr is not None:print('WJ backup warning: '+self.value['message'],file=sys.stderr,flush=True)
            if raise_failure:raise
            return None
        self.value={'state':'created','phase':phase,'path':str(path.name),
                    'message':'已创建并校验新恢复点'}
        return path

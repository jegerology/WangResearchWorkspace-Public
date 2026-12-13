"""Disposable local content transport fixture; not a production NAS adapter."""
import hashlib
from pathlib import Path
import re
import tempfile

HASH = re.compile(r'[0-9a-f]{64}')
LIMIT = 16 * 1024 * 1024


class LocalFixture:
    def __init__(self, root):
        self.root = Path(root).resolve(strict=True)
        if not self.root.is_dir():
            raise ValueError('fixture directory required')

    def _path(self, digest):
        if not isinstance(digest,str) or not HASH.fullmatch(digest):
            raise ValueError('invalid digest')
        path = self.root / digest
        if path.is_symlink():
            raise ValueError('symlink refused')
        return path

    def read(self, digest):
        path = self._path(digest)
        with path.open('rb') as f:
            data = f.read(LIMIT+1)
        if len(data)>LIMIT or hashlib.sha256(data).hexdigest()!=digest:
            raise ValueError('corrupt object')
        return data

    def publish(self, data):
        if type(data) is not bytes or len(data)>LIMIT:
            raise ValueError('invalid fixture bytes')
        digest = hashlib.sha256(data).hexdigest()
        path = self._path(digest)
        if path.exists():
            self.read(digest)
            return digest
        with tempfile.NamedTemporaryFile(dir=self.root, delete=False) as f:
            tmp = Path(f.name)
            try:
                f.write(data)
                f.flush()
            except BaseException:
                f.close()
                tmp.unlink(missing_ok=True)
                raise
        try:
            try:
                path.hardlink_to(tmp)  # atomic no-clobber publication on supported fixture filesystem
            except FileExistsError:
                pass
            self.read(digest)
        finally:
            tmp.unlink(missing_ok=True)
        return digest

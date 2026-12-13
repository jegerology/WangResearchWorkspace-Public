"""Conservative Windows filename and ZIP namespace admission."""
import re
import stat
import unicodedata

RESERVED = {'CON', 'PRN', 'AUX', 'NUL', 'CONIN$', 'CONOUT$',
            *(f'{prefix}{digit}' for prefix in ('COM', 'LPT') for digit in '123456789¹²³')}


def validate_name(name):
    if type(name) is not str or not name:
        raise ValueError('Invalid Windows member name')
    parts = name.split('/')
    for part in parts:
        if (not part or part in ('.', '..') or part.endswith((' ', '.')) or
                re.search(r'[\x00-\x1f<>:"|?*\\]', part) or
                part.split('.', 1)[0].rstrip(' ').upper() in RESERVED):
            raise ValueError('Unsafe Windows member: ' + repr(name))
    return parts


def key(name):
    return unicodedata.normalize('NFC', name).casefold()


class MemberIndex:
    """Reject file/parent conflicts and conservative case/Unicode aliases."""
    def __init__(self):
        self.paths = {}

    def add(self, name):
        parts = validate_name(name)
        pending = []
        for i in range(1, len(parts) + 1):
            path = '/'.join(parts[:i])
            directory = i < len(parts)
            ident = key(path)
            old = self.paths.get(ident)
            if old is not None:
                if not directory or old != (path, True):
                    raise ValueError('Conflicting Windows member: ' + repr(name))
            else:
                pending.append((ident, (path, directory)))
        self.paths.update(pending)


def ordinary_stat(s):
    return (stat.S_ISDIR(s.st_mode) or stat.S_ISREG(s.st_mode)) and not (
        getattr(s, 'st_file_attributes', 0) & getattr(stat, 'FILE_ATTRIBUTE_REPARSE_POINT', 1024))


def regular_zip_member(info):
    # orig_filename retains a NUL that ZipInfo.filename may truncate.
    validate_name(info.orig_filename)
    mode = stat.S_IFMT(info.external_attr >> 16)
    if info.is_dir() or info.external_attr & 0x10 or mode not in (0, stat.S_IFREG):
        raise ValueError('Not an ordinary ZIP file member')
    return info.orig_filename

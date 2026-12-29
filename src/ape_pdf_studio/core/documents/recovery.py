"""One private, broker-owned recovery copy per modified GUI document."""
import re
import shutil
import time
from uuid import uuid4

from .docx_export import atomic_copy
from ..security.private_work import check_budget, lease, private_acl, work_root
from ..security.policy import MAX_FILE_BYTES


class RecoveryCopy:
    def __init__(self, folder=None):
        self.folder = folder or work_root() / ("recovery_" + uuid4().hex)
        if folder is None:
            self.folder.mkdir(mode=0o700)
            private_acl(self.folder)
        self.path = self.folder / "revision.pdf"
        self.release = lease(self.folder / ".lease")

    def update(self, editor):
        check_budget(self.folder, editor.path.stat().st_size)
        atomic_copy(editor.path, self.path, artifact_root=editor._root, zone=editor._zone)

    def close(self, *, discard=False):
        if self.release:
            self.release()
            self.release = None
        if discard:
            shutil.rmtree(self.folder, ignore_errors=True)


def pending(max_age=24*3600):
    root = work_root()
    now = time.time()
    for folder in root.glob("recovery_*"):
        if not re.fullmatch("recovery_[0-9a-f]{32}", folder.name):
            continue
        copy = None
        try:
            if (not folder.is_dir() or folder.is_symlink() or folder.resolve().parent != root
                    or getattr(folder.lstat(), "st_file_attributes", 0) & 0x400):
                continue
            lock = folder / ".lease"
            if lock.is_symlink() or (lock.exists() and getattr(lock.lstat(), "st_file_attributes", 0) & 0x400):
                continue
            copy = RecoveryCopy(folder)
            if not copy.path.exists():
                if now - folder.stat().st_mtime > max_age:
                    copy.close(discard=True)
                continue
            info = copy.path.lstat()
            if (copy.path.is_symlink() or getattr(info, "st_file_attributes", 0) & 0x400
                    or not copy.path.is_file() or info.st_nlink != 1):
                continue
            if now - info.st_mtime > max_age or not 0 < info.st_size <= MAX_FILE_BYTES:
                copy.close(discard=True)
                continue
            yield copy
        except OSError:
            continue
        finally:
            if copy:
                copy.close()

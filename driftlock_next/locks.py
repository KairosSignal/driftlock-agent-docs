"""Advisory lock without importing platform-specific modules during CLI startup."""
from contextlib import contextmanager, nullcontext
from pathlib import Path
import os
import sys

@contextmanager
def exclusive(path, *, dir_fd=None, blocking=True):
    if not blocking and os.name != "posix":
        from .common import fail
        fail("LOCK_UNSUPPORTED","Nonblocking writes require POSIX locks")
    path=Path(path)
    if os.name == "nt":
        import stat
        from .common import fail

        def check_handle(handle=None):
            item = path.lstat()
            if (not stat.S_ISREG(item.st_mode) or item.st_nlink != 1 or
                    item.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT):
                fail("UNSAFE_LOCK", "Expected a regular unaliased lock")
            if handle is not None and not os.path.samestat(item, os.fstat(handle)):
                fail("LOCK_INODE_CHANGED", "Lock changed before acquisition")

        if os.path.lexists(path):
            check_handle()
    flags=os.O_CREAT | os.O_RDWR | getattr(os, "O_NOFOLLOW",0)
    fd=_verified_file(dir_fd,path.name,flags) if dir_fd is not None else os.open(path,flags,0o600)
    try:
        if os.name == "nt":
            import msvcrt
            # A byte-range lock can extend past EOF. Reading byte zero first
            # races an existing lock owner and fails with WinError 33 / EACCES.
            check_handle(fd)
            os.lseek(fd, 0, os.SEEK_SET)
            import time
            for attempt in range(200):
                try:
                    msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
                    break
                except OSError:
                    if attempt == 199: raise
                    time.sleep(.05)
            try:
                check_handle(fd)
                yield
            finally:
                os.lseek(fd, 0, os.SEEK_SET)
                msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
        else:
            import fcntl
            fcntl.flock(fd, fcntl.LOCK_EX if blocking else fcntl.LOCK_EX | fcntl.LOCK_NB)
            if dir_fd is not None:
                import stat
                from .common import fail
                now=os.stat(path.name, dir_fd=dir_fd, follow_symlinks=False)
                own=os.fstat(fd)
                if (now.st_dev,now.st_ino)!=(own.st_dev,own.st_ino) or not stat.S_ISREG(now.st_mode):
                    fail("LOCK_INODE_CHANGED","Lock path was replaced before ownership established")
            try: yield None if blocking else fd
            finally: fcntl.flock(fd, fcntl.LOCK_UN)
    finally:
        os.close(fd)

def checked_private_directory(path, anchor):
    """Reject symlink parent paths and paths escaping a trusted Git common-dir."""
    path = Path(path)
    anchor = Path(anchor).resolve()
    if not path.is_relative_to(anchor):
        from .common import fail
        fail("UNSAFE_LEDGER_DIR", "Directory escapes Git common dir")
    current = anchor
    from .common import fail
    for part in path.relative_to(anchor).parts:
        current = current / part
        if current.is_symlink():
            fail("UNSAFE_LEDGER_DIR", f"Symlink in ledger directory: {current}")
        if not current.exists():
            current.mkdir(mode=0o700)
        if not current.is_dir() or current.is_symlink():
            fail("UNSAFE_LEDGER_DIR", f"Not a real directory: {current}")
    return path

@contextmanager
def pinned_directory(directory, anchor):
    """Anchor POSIX mutations to a non-following directory fd, not path strings."""
    directory=Path(directory)
    anchor=Path(anchor).resolve()
    if not directory.is_relative_to(anchor):
        from .common import fail
        fail("UNSAFE_MUTATION_ROOT","Mutation destination outside pinned anchor")
    if os.name == "nt":
        # Windows has no Python openat(dir_fd) support; use native NTFS ACLs
        # and exclusive locking. This is not a claim of POSIX-level pinning.
        yield None
        return
    from .common import fail
    flags=os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    fds=[]
    try:
        first=os.open(anchor,flags)
        fds.append(first)
        for part in directory.relative_to(anchor).parts:
            descriptor=os.open(part,flags,dir_fd=fds[-1])
            fds.append(descriptor)
    except (OSError,ValueError) as exc:
        fail("UNSAFE_MUTATION_ROOT",f"Cannot pin directory: {exc}")
    else:
        yield fds[-1]
    finally:
        for fd in reversed(fds):
            os.close(fd)

def _verified_file(fd,name,flags):
    import stat
    from .common import fail
    nofollow = getattr(os, "O_NOFOLLOW", 0)
    opts = flags | nofollow
    try:
        descriptor = os.open(name, opts, 0o600, dir_fd=fd)
    except FileNotFoundError:
        # Concurrent first opens of a persistent lock can return ENOENT on
        # macOS. Only join a lock another writer created. Never recreate it
        # on retry or relax the no-follow and identity checks below.
        if sys.platform != "darwin" or opts != (os.O_RDWR | os.O_CREAT | nofollow):
            raise
        descriptor = os.open(name, opts & ~os.O_CREAT, 0o600, dir_fd=fd)
    try:
        meta=os.fstat(descriptor)
        current=os.stat(name,dir_fd=fd,follow_symlinks=False)
        if not stat.S_ISREG(meta.st_mode) or meta.st_nlink!=1 or (
           meta.st_ino,meta.st_dev)!=(current.st_ino,current.st_dev):
            fail("UNSAFE_FILE_INODE","Unexpected lock/content file identity")
        return descriptor
    except BaseException:
        os.close(descriptor)
        raise

def anchored_read_text(fd,name,limit=4194304):
    from .common import fail
    try:
        desc=_verified_file(fd,name,os.O_RDONLY)
    except FileNotFoundError:
        return ""
    try:
        data=bytearray()
        while len(data)<=limit:
            part=os.read(desc,min(65536,limit+1-len(data)))
            if not part:break
            data.extend(part)
        if len(data)>limit:fail("FILE_TOO_LARGE","Governed file exceeds allowed size")
        return bytes(data).decode("utf-8")
    finally:
        os.close(desc)

def anchored_replace_text(fd,name,text, *, commit_guard=None):
    """Stage and flush outside any short-lived authority check around rename."""
    import secrets
    scratch=".driftlock-atomic-"+secrets.token_hex(12)
    desc=_verified_file(fd,scratch,os.O_WRONLY|os.O_CREAT|os.O_EXCL)
    try:
        payload=text.encode("utf-8")
        with os.fdopen(desc,"wb") as out:
            desc=-1
            out.write(payload);out.flush();os.fsync(out.fileno())
        with (commit_guard() if commit_guard is not None else nullcontext()):
            os.replace(scratch,name,src_dir_fd=fd,dst_dir_fd=fd)
        os.fsync(fd)
    finally:
        if desc>=0:os.close(desc)
        try:os.unlink(scratch,dir_fd=fd)
        except FileNotFoundError:pass


@contextmanager
def resources(directory, claims, instance, timeout=5):
    """Bounded local kernel locks in a shared, trusted directory.

    Each claim is (tuple of canonical identifiers, 'read' or 'write').
    Take shared locks on ancestors, strongest requested mode at each leaf.
    A separate durable transaction marker must guard uncertain side effects.
    """
    import json
    import time
    from .common import fail
    from .policy import fingerprint

    if os.name != "posix":
        fail("LOCK_UNSUPPORTED", "Use the native target lock")
    import fcntl
    directory = Path(directory)
    if directory.resolve() != directory or not directory.is_dir() or not 0 <= timeout <= 60:
        fail("LOCK_SCOPE", "Expected trusted absolute lock directory and bounded timeout")
    modes = {}
    for key, mode in claims:
        if (not isinstance(key, tuple) or not key or not all(isinstance(s, str) and s for s in key)
                or mode not in ("read", "write")):
            fail("LOCK_KEY", "Expected a physical resource hierarchy and access mode")
        for i in range(1, len(key) + 1):
            prefix = key[:i]
            modes[prefix] = modes.get(prefix, False) or (i == len(key) and mode == "write")
    deadline = time.monotonic() + timeout
    descriptors = []
    with pinned_directory(directory, directory) as parent:
        try:
            for key, write in sorted(modes.items()):
                name = fingerprint(key) + ".lock"
                fd = _verified_file(parent, name, os.O_RDWR | os.O_CREAT)
                descriptors.append(fd)
                while True:
                    try:
                        fcntl.flock(fd, fcntl.LOCK_NB | (fcntl.LOCK_EX if write else fcntl.LOCK_SH))
                        break
                    except BlockingIOError:
                        if time.monotonic() >= deadline:
                            last = os.pread(fd, 2048, 0).decode(errors="replace")
                            fail("RESOURCE_BUSY", f"{key}: check active locks and pending transactions. Last writer {last}")
                        time.sleep(.01)
                if not os.path.samestat(os.fstat(fd), os.stat(name, dir_fd=parent, follow_symlinks=False)):
                    fail("LOCK_INODE_CHANGED", name)
                if write:
                    data = json.dumps(dict(instance=instance, pid=os.getpid(), start=time.time())).encode()
                    os.ftruncate(fd, 0)
                    os.pwrite(fd, data, 0)
            yield
        finally:
            for fd in reversed(descriptors):
                os.close(fd)

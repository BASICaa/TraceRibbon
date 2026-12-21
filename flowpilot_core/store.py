"""One authoritative local map, with a separate read-only recovery copy."""
from __future__ import annotations

import hashlib
import json
import os
import stat
import tempfile
import uuid
from contextlib import contextmanager
from pathlib import Path

SCHEMA = 1
MAX_MAP = 128 * 1024 * 1024


class MapError(Exception):
    """Stable failure code. Do not include source or private notes in errors."""


def digest(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def encode(value) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def linked(info) -> bool:
    return stat.S_ISLNK(info.st_mode) or bool(
        getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    )


def read_bytes(path: Path, limit: int) -> bytes:
    """Refuse linked files and replacements between stat, open and read."""
    info = path.lstat()
    if linked(info) or not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise MapError("unsafe_file")
    if info.st_size > limit:
        raise MapError("too_large")
    with path.open("rb", buffering=0) as f:
        if not os.path.samestat(info, os.fstat(f.fileno())):
            raise MapError("file_changed")
        data = f.read(info.st_size + 1)
        after = os.fstat(f.fileno())
    if (len(data) != info.st_size or info.st_mtime_ns != after.st_mtime_ns
            or not os.path.samestat(info, path.lstat())):
        raise MapError("file_changed")
    return data


@contextmanager
def indexing_lock(store):
    """Reserve a workspace before discovery, including before .flowpilot exists."""
    store.check_root()
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes
        api = ctypes.WinDLL("kernel32", use_last_error=True)
        create = api.CreateMutexW
        create.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
        create.restype = wintypes.HANDLE
        api.CloseHandle.argtypes = api.ReleaseMutex.argtypes = [wintypes.HANDLE]
        # A non-owner never waits. Windows drops the handle on process exit.
        identity = digest(encode([store.identity.st_dev, store.identity.st_ino]))
        ctypes.set_last_error(0)
        handle = create(None, True, "Local\\TraceRibbon-" + identity)
        existed = ctypes.get_last_error() == 183
        if not handle:
            raise MapError("busy")
        try:
            if existed:
                raise MapError("busy")
            yield
        finally:
            if not existed:
                api.ReleaseMutex(handle)
            api.CloseHandle(handle)
    else:
        import fcntl
        fd = os.open(store.root, os.O_RDONLY | os.O_DIRECTORY)
        try:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError as exc:
                raise MapError("busy") from exc
            yield
        finally:
            os.close(fd)


@contextmanager
def _lock(marker: Path):
    # Lock outside the marker contents so Windows readers can still check them.
    info = marker.lstat()
    if linked(info) or not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise MapError("unsafe_owner")
    with marker.open("r+b") as f:
        if not os.path.samestat(info, os.fstat(f.fileno())):
            raise MapError("unsafe_owner")
        try:
            if os.name == "nt":
                import msvcrt
                f.seek(4096)
                msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise MapError("busy") from exc
        yield  # Closing the descriptor releases the lock, including on process exit.


def _replace(target, data, before_publish):
    fd, temp = tempfile.mkstemp(dir=target.parent, prefix=".pending-")
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        before_publish()
        os.replace(temp, target)
    finally:
        Path(temp).unlink(missing_ok=True)


class Store:
    def __init__(self, root):
        supplied = Path(root).absolute()
        try:
            self.root = supplied.resolve(strict=True)
            self.identity = self.root.stat()
            if self.root != supplied or not self.root.is_dir() or linked(supplied.lstat()):
                raise MapError("invalid_root")
        except (OSError, RuntimeError) as exc:
            raise MapError("invalid_root") from exc
        self.binding = digest(encode([os.path.normcase(str(self.root)),
                                      self.identity.st_dev, self.identity.st_ino]))
        self.directory = self.root / ".flowpilot"
        self.scope = ()
        self.marker = self.directory / "owner.json"
        self.primary = self.directory / "project.json"
        self.backup = self.directory / "recovery.json"
        self.warning = None

    def check_root(self):
        try:
            if (self.root.resolve(strict=True) != self.root
                    or not os.path.samestat(self.identity, self.root.stat())):
                raise MapError("wrong_project")
        except (OSError, RuntimeError) as exc:
            raise MapError("wrong_project") from exc

    def _owner(self):
        self.check_root()
        try:
            info = self.directory.lstat()
        except FileNotFoundError:
            return None
        if linked(info) or not stat.S_ISDIR(info.st_mode):
            raise MapError("unknown_directory")
        try:
            owner = json.loads(read_bytes(self.marker, 1024))
            if owner["format"] != "flowpilot-map" or not isinstance(owner["id"], str):
                raise ValueError
            if owner["binding"] != self.binding:
                raise MapError("wrong_project")
            return owner["id"]
        except (KeyError, TypeError, ValueError, OSError) as exc:
            raise MapError("unknown_directory") from exc

    def _load(self, file, project_id):
        try:
            envelope = json.loads(read_bytes(file, MAX_MAP))
            data = envelope["data"]
            if data["schema"] != SCHEMA:
                raise MapError("unsupported_schema")
            if data["project_id"] != project_id or data["binding"] != self.binding:
                raise MapError("wrong_project")
            if (digest(encode(data)) != envelope["sha256"]
                    or type(data["revision"]) is not int or data["revision"] < 1
                    or not isinstance(data["index"], dict)
                    or not isinstance(data["work"], dict)):
                raise ValueError
            return data
        except FileNotFoundError as exc:
            raise MapError("missing_map") from exc
        except (KeyError, TypeError, ValueError, RecursionError) as exc:
            raise MapError("damaged_map") from exc

    def read(self, *, recovery=False):
        owner = self._owner()
        if owner is None:
            if recovery:
                raise MapError("missing_map")
            return None
        return self._load(self.backup if recovery else self.primary, owner)

    @contextmanager
    def _writer(self, owner, first):
        if not first:
            with _lock(self.marker):
                yield
            return
        try:
            self.directory.mkdir(mode=0o700)
        except FileExistsError as exc:
            raise MapError("revision_conflict") from exc
        identity = self.directory.lstat()
        marker = encode(dict(format="flowpilot-map", binding=self.binding, id=owner))
        with self.marker.open("xb") as f:
            f.write(marker)
        try:
            with _lock(self.marker):
                yield
        except Exception:
            # Undo only our own unused reservation. An existing, replaced or
            # populated folder must remain available for explicit recovery.
            try:
                if (self._owner() == owner and os.path.samestat(identity, self.directory.lstat())
                        and list(self.directory.iterdir()) == [self.marker]
                        and read_bytes(self.marker, 1024) == marker):
                    self.marker.unlink()
                    self.directory.rmdir()
            except (OSError, MapError):
                pass
            raise

    def commit(self, previous, *, index=None, work=None, validate=None, before_publish=None):
        """Compare and swap. A successful primary replace is the commit point."""
        self.warning = None
        owner = self._owner()
        first = previous is None
        if first != (owner is None):
            raise MapError("revision_conflict")
        if first:
            owner = uuid.uuid4().hex
            if validate:
                validate()

        with self._writer(owner, first):
            if self._owner() != owner:
                raise MapError("wrong_project")
            current = None if first else self._load(self.primary, owner)
            if current != previous:
                raise MapError("revision_conflict")
            if not first:
                try:
                    self._load(self.backup, owner)
                except MapError as exc:
                    if str(exc) != "missing_map":
                        raise
            revision = 1 if first else current["revision"] + 1
            base = current or {"work": {}, "index": {}}
            data = dict(schema=SCHEMA, project_id=owner, binding=self.binding,
                        revision=revision, index=base["index"] if index is None else index,
                        work=base["work"] if work is None else work)
            if not isinstance(data["index"], dict) or not isinstance(data["work"], dict):
                raise MapError("invalid_document")
            raw = encode(dict(data=data, sha256=digest(encode(data))))
            if len(raw) > MAX_MAP:
                raise MapError("too_large")

            def guard():
                if validate:
                    validate()
                if self._owner() != owner:
                    raise MapError("wrong_project")
                if first:
                    if os.path.lexists(self.primary) or os.path.lexists(self.backup):
                        raise MapError("revision_conflict")
                elif self._load(self.primary, owner) != current:
                    raise MapError("revision_conflict")
                if before_publish:
                    before_publish()

            _replace(self.primary, raw, guard)
            try:
                def check_backup():
                    if self._owner() != owner:
                        raise MapError("wrong_project")
                    if os.path.lexists(self.backup):
                        self._load(self.backup, owner)

                _replace(self.backup, raw, check_backup)
            except (OSError, MapError):
                self.warning = "recovery_copy_outdated"
            return data

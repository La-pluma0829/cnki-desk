import hashlib
import os
import re
import shutil
from pathlib import Path
from tempfile import NamedTemporaryFile

from .domain import DeskError


def digest(path):
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def archive(path, originals):
    if path.suffix.lower() in (".part", ".crdownload", ".tmp") or path.stat().st_size < 64:
        raise DeskError("下载文件为空或不完整")
    with path.open("rb") as stream:
        header = stream.read(8)
        if header.startswith(b"%PDF-"):
            stream.seek(max(path.stat().st_size - 2048, 0))
            if not stream.read().rstrip().endswith(b"%%EOF"):
                raise DeskError("PDF 文件不完整")
            ext = ".pdf"
        elif header.startswith((b"CAJ\x00", b"HN\x00", b"KDH ")):
            ext = ".caj"
        else:
            raise DeskError("文件格式异常，未识别为 PDF 或 CAJ")
    key = digest(path)
    dest = originals / (key + ext)
    duplicate = dest.exists() and digest(dest) == key
    if not duplicate:
        os.replace(path, dest)
    else:
        path.unlink()
    return dest, duplicate


def friendly_name(title, file):
    clean = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", title)[:55].strip(" .")
    return f"{clean or 'CNKI'}-{file.stem[:12]}{file.suffix}"


def local_path(value):
    value = os.fspath(value)
    if "\x00" in value or value.replace("\\", "/").startswith("//"):
        raise ValueError("Invalid local path")
    path = Path(value)
    if not path.is_absolute():
        raise ValueError("Absolute path required")
    resolved = path.resolve()
    if resolved.as_posix().startswith("//"):
        raise ValueError("Network paths are unsupported")
    return resolved


def configured_root():
    try:
        return local_path(os.getenv("CNKI_DESK_SYNC_ROOT", ""))
    except (ValueError, OSError, RuntimeError):
        return None


def delivery_directory(folder, expected_root=None):
    root = configured_root()
    if root is None or (expected_root is not None and root != expected_root):
        raise ValueError("Missing or changed sync root")
    directory = local_path(folder)
    if not directory.is_relative_to(root):
        raise ValueError("Outside sync root")
    return directory


def deliver(file, title, folder, expected_root=None):
    directory = delivery_directory(folder, expected_root)
    dest = directory / friendly_name(title, file)
    if dest.is_symlink():
        raise OSError("Unsafe destination")
    tmp = None
    try:
        with NamedTemporaryFile(dir=directory, suffix=".part", delete=False) as output:
            tmp = Path(output.name)
            with file.open("rb") as source:
                shutil.copyfileobj(source, output)
        if digest(tmp) != file.stem:
            raise OSError("incomplete copy")
        if dest.exists():
            if digest(dest) != file.stem:
                raise OSError("name conflict")
        else:
            os.replace(tmp, dest)
    finally:
        if tmp is not None:
            tmp.unlink(missing_ok=True)

"""OS file operations for Mini Notepad."""

import os, shutil, stat
from datetime import datetime


def ensure_txt(path: str) -> str:
    return path if os.path.splitext(path)[1] else f"{path}.txt"


def is_writable(path: str) -> bool:
    try:
        return bool(os.stat(path).st_mode & stat.S_IWRITE) and os.access(path, os.W_OK)
    except OSError:
        return False


def read_text(path: str) -> str:
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        return f.read()


def write_text(path: str, text: str) -> None:
    if os.path.exists(path) and not is_writable(path):
        raise PermissionError(f"File is read-only: {path}")
    with open(path, "w", encoding="utf-8", newline="") as f:
        f.write(text)


def rename_file(path: str, new_name: str) -> str:
    new_name = new_name.strip()
    if not new_name or os.sep in new_name or (os.altsep and os.altsep in new_name):
        raise ValueError("Invalid file name.")
    new_path = os.path.join(os.path.dirname(path), new_name)
    if os.path.exists(new_path):
        raise FileExistsError(f"'{new_name}' already exists.")
    os.rename(path, new_path)
    return new_path


def copy_or_move(src: str, dest_dir: str, move: bool = False) -> str:
    dest = os.path.join(dest_dir, os.path.basename(src))
    if os.path.exists(dest):
        raise FileExistsError(f"Already exists: {dest}")
    return shutil.move(src, dest) if move else shutil.copy2(src, dest)


def get_info(path: str) -> str:
    st = os.stat(path)
    abs_path = os.path.abspath(path)
    ext = os.path.splitext(abs_path)[1].lower() or "None"
    mtime = datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M:%S")
    mode = "Writable" if is_writable(abs_path) else "Read-only"
    return (
        f"Name: {os.path.basename(abs_path)}\n"
        f"Path: {abs_path}\n"
        f"Size: {st.st_size} bytes\n"
        f"Type: {ext}\n"
        f"Modified: {mtime}\n"
        f"Status: {mode}"
    )

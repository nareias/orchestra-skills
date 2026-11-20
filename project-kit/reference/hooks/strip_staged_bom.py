"""Strip UTF-8 BOMs from staged regular text files, including partial commits.

Called by the pre-commit hook next to it. Standard library only. It rewrites the staged blob without the BOM, re-stages
it, and fixes the working-tree file too when that still holds exactly the staged bytes. Child processes start
windowless on Windows (CREATE_NO_WINDOW), so a commit from a GUI or pythonw parent opens no console.

Edit TEXT_SUFFIXES to match the text files your repo tracks.
"""

from __future__ import annotations

from codecs import BOM_UTF8
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import NamedTemporaryFile, TemporaryDirectory, TemporaryFile


TEXT_SUFFIXES = (b".py", b".md", b".json", b".toml", b".yml", b".yaml", b".txt")
REGULAR_MODES = (b"100644", b"100755")
CHUNK_SIZE = 64 * 1024
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)  # 0 off Windows


def git(*args, **kwargs):
    # Inherit cwd and Git's environment, including GIT_INDEX_FILE for partial commits.
    return subprocess.run(["git", *args], stdout=subprocess.PIPE, check=True, creationflags=NO_WINDOW, **kwargs).stdout


def staged_text():
    records = git(
        "diff", "--cached", "--raw", "-z", "--no-abbrev", "--no-renames",
        "--no-ext-diff", "--diff-filter=AMT", "--ita-invisible-in-index", "--",
    ).split(b"\0")
    entries = []
    for metadata, path in zip(records[0:-1:2], records[1:-1:2]):
        _, mode, _, object_id, _ = metadata.split()
        if mode in REGULAR_MODES and path.endswith(TEXT_SUFFIXES):
            entries.append((path, mode, object_id))
    return entries


def strip_blobs(object_ids, directory):
    repairs = {}
    # A file for the requests lets Git read and write at its own pace without filling two pipes.
    with TemporaryFile() as requests:
        for object_id in object_ids:
            requests.write(object_id + b"\n")
        requests.seek(0)
        with subprocess.Popen(["git", "cat-file", "--batch"], stdin=requests, stdout=subprocess.PIPE,
                              creationflags=NO_WINDOW) as batch:
            for object_id in object_ids:
                returned_id, kind, size = batch.stdout.readline().split()
                if (returned_id, kind) != (object_id, b"blob"):
                    raise ValueError(f"Unexpected Git object {returned_id!r} ({kind!r})")
                size = int(size)
                prefix = batch.stdout.read(min(len(BOM_UTF8), size))
                remaining = size - len(prefix)
                repair = None
                if prefix == BOM_UTF8:
                    repaired_path = directory / object_id.decode("ascii")
                    repair = repaired_path.open("wb")
                    repairs[object_id] = repaired_path
                try:
                    while remaining:
                        chunk = batch.stdout.read(min(CHUNK_SIZE, remaining))
                        if not chunk:
                            raise ValueError("Truncated Git blob")
                        remaining -= len(chunk)
                        if repair is not None:
                            repair.write(chunk)
                finally:
                    if repair is not None:
                        repair.close()
                if batch.stdout.read(1) != b"\n":
                    raise ValueError("Missing Git blob delimiter")
            if batch.wait():
                raise ValueError("git cat-file failed")
    return repairs


def hash_repairs(repairs):
    # --stdin-paths is line-delimited and accepts Git C-quoted filenames.
    paths = []
    for path in repairs.values():
        name = os.fsencode(path.as_posix())
        name = name.replace(b"\\", b"\\\\").replace(b'"', b'\\"').replace(b"\n", b"\\n")
        paths.append(b'"' + name + b'"\n')
    new_ids = git("hash-object", "-w", "--no-filters", "--stdin-paths", input=b"".join(paths)).splitlines()
    return dict(zip(repairs, new_ids, strict=True))


def update_worktree(path, repaired_path):
    working = Path.cwd() / os.fsdecode(path)
    temporary = None
    try:
        # Skip paths removed or replaced by a symlink, including in a parent directory.
        if not working.is_file() or working.resolve() != working:
            return
        with working.open("rb") as original, repaired_path.open("rb") as repaired:
            if original.read(len(BOM_UTF8)) != BOM_UTF8:
                return
            while True:
                chunk = repaired.read(CHUNK_SIZE)
                if original.read(len(chunk) or 1) != chunk:
                    return
                if not chunk:
                    break
            compared = os.fstat(original.fileno())

        # Replacing atomically also preserves any other paths hard-linked to the old bytes.
        with NamedTemporaryFile(dir=working.parent, delete=False) as output, repaired_path.open("rb") as repaired:
            temporary = Path(output.name)
            shutil.copyfileobj(repaired, output)
        temporary.chmod(compared.st_mode)
        current = working.lstat()
        if (current.st_ino, current.st_size, current.st_mtime_ns) == (
            compared.st_ino, compared.st_size, compared.st_mtime_ns
        ):
            temporary.replace(working)
    except OSError as error:
        print(f"pre-commit: could not update {os.fsdecode(path)!r} in the worktree: {error}", file=sys.stderr)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def main():
    entries = staged_text()
    if not entries:
        return
    with TemporaryDirectory() as temp:
        repairs = strip_blobs(dict.fromkeys(entry[2] for entry in entries), Path(temp))
        if not repairs:
            return
        new_ids = hash_repairs(repairs)
        updates = [(path, mode, object_id) for path, mode, object_id in entries if object_id in repairs]
        git("update-index", "-z", "--index-info", input=b"".join(
            mode + b" " + new_ids[object_id] + b"\t" + path + b"\0"
            for path, mode, object_id in updates
        ))
        for path, _, object_id in updates:
            print(f"pre-commit: stripping UTF-8 BOM from {os.fsdecode(path)!r}", file=sys.stderr)
            update_worktree(path, repairs[object_id])


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        sys.exit(f"pre-commit: {error}")

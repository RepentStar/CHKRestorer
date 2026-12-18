from collections.abc import Callable
from datetime import datetime
from pathlib import Path

from chkrestorer.domain import FileCandidate, ScanRequest


class Scanner:
    def scan(
        self,
        request: ScanRequest,
        progress: Callable[[int, str], None] | None = None,
        cancel: Callable[[], bool] | None = None,
    ) -> list[FileCandidate]:
        source_dir = request.source_dir.expanduser().resolve()
        if not source_dir.is_dir():
            raise NotADirectoryError(source_dir)

        excluded_dir = (
            request.excluded_dir.expanduser().resolve() if request.excluded_dir is not None else None
        )
        extensions = {
            extension.lower() if extension.startswith(".") else f".{extension.lower()}"
            for extension in request.extensions
        }
        candidates: list[FileCandidate] = []
        visited_directories: set[Path] = set()

        def visit(directory: Path) -> None:
            if cancel is not None and cancel():
                return
            directory = directory.resolve()
            if directory in visited_directories:
                return
            visited_directories.add(directory)
            try:
                entries = sorted(directory.iterdir(), key=lambda path: (path.name.casefold(), path.name))
            except OSError:
                return

            for entry in entries:
                if cancel is not None and cancel():
                    return
                if entry.is_dir():
                    if excluded_dir is not None and entry.resolve() == excluded_dir:
                        continue
                    if request.recursive:
                        visit(entry)
                    continue
                if not entry.is_file() or entry.suffix.lower() not in extensions:
                    continue
                try:
                    metadata = entry.stat()
                except OSError:
                    continue
                candidate = FileCandidate(
                    source_path=entry.resolve(),
                    file_name=entry.name,
                    size_bytes=metadata.st_size,
                    modified_at=datetime.fromtimestamp(metadata.st_mtime),
                    scan_order=len(candidates),
                )
                candidates.append(candidate)
                if progress is not None:
                    progress(len(candidates), str(candidate.source_path))

        visit(source_dir)
        return candidates

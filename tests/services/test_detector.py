from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import filetype

from chkrestorer.domain import FileCandidate
from chkrestorer.services.detector import Detector


def _candidate(path: Path) -> FileCandidate:
    return FileCandidate(path, path.name, 4, datetime.now(), 0)


def test_detect_returns_filetype_metadata(monkeypatch, tmp_path: Path) -> None:
    path = tmp_path / "fragment.chk"
    path.write_bytes(b"data")
    monkeypatch.setattr(
        filetype,
        "guess",
        lambda actual: SimpleNamespace(extension="jpg", mime="image/jpeg"),
    )

    result = Detector().detect(_candidate(path))

    assert result.extension == "jpg"
    assert result.mime_type == "image/jpeg"
    assert result.recognizer == "filetype"
    assert result.confidence == 1.0
    assert result.explanation == "Recognized as image/jpeg (.jpg) by filetype"


def test_detect_returns_safe_unrecognized_result_when_no_kind(monkeypatch, tmp_path: Path) -> None:
    path = tmp_path / "unknown.chk"
    path.write_bytes(b"data")
    monkeypatch.setattr(filetype, "guess", lambda actual: None)

    result = Detector().detect(_candidate(path))

    assert result.extension is None
    assert result.mime_type is None
    assert result.recognizer == "filetype"
    assert result.confidence == 0.0
    assert result.explanation == "filetype could not recognize this file"


def test_detect_handles_expected_read_errors(monkeypatch, tmp_path: Path) -> None:
    path = tmp_path / "gone.chk"
    candidate = FileCandidate(path, path.name, 0, datetime.now(), 0)

    def raise_os_error(actual):
        raise OSError("unavailable")

    monkeypatch.setattr(filetype, "guess", raise_os_error)

    result = Detector().detect(candidate)

    assert result.extension is None
    assert result.explanation == "Unable to read file for type detection: unavailable"


def test_detect_many_reports_progress_and_honors_cancel(tmp_path: Path) -> None:
    paths = [tmp_path / f"{index}.chk" for index in range(3)]
    candidates = [FileCandidate(path, path.name, 0, datetime.now(), index) for index, path in enumerate(paths)]
    progress: list[tuple[int, str]] = []

    results = Detector().detect_many(
        candidates,
        progress=lambda count, path: progress.append((count, path)),
        cancel=lambda: len(progress) >= 2,
    )

    assert len(results) == 2
    assert [count for count, _ in progress] == [1, 2]

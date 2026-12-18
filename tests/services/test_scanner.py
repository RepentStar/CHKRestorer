from pathlib import Path

import pytest

from chkrestorer.domain import ScanRequest
from chkrestorer.services.scanner import Scanner


def test_scan_selects_chk_case_insensitively_and_orders_paths(tmp_path: Path) -> None:
    (tmp_path / "z.CHK").write_bytes(b"z")
    nested = tmp_path / "nested"
    nested.mkdir()
    (nested / "a.ChK").write_bytes(b"aa")
    (nested / "ignore.txt").write_bytes(b"x")

    candidates = Scanner().scan(ScanRequest(tmp_path))

    assert [candidate.source_path for candidate in candidates] == [
        nested / "a.ChK",
        tmp_path / "z.CHK",
    ]
    assert [candidate.scan_order for candidate in candidates] == [0, 1]
    assert [candidate.size_bytes for candidate in candidates] == [2, 1]


def test_scan_excludes_output_directory_inside_source(tmp_path: Path) -> None:
    (tmp_path / "keep.chk").touch()
    output = tmp_path / "recovered"
    output.mkdir()
    (output / "prior.chk").touch()

    candidates = Scanner().scan(ScanRequest(tmp_path, excluded_dir=output))

    assert [candidate.file_name for candidate in candidates] == ["keep.chk"]


def test_scan_reports_progress_and_stops_when_cancelled(tmp_path: Path) -> None:
    for name in ("a.chk", "b.chk", "c.chk"):
        (tmp_path / name).touch()
    progress: list[tuple[int, str]] = []

    candidates = Scanner().scan(
        ScanRequest(tmp_path),
        progress=lambda count, path: progress.append((count, path)),
        cancel=lambda: len(progress) >= 2,
    )

    assert [candidate.file_name for candidate in candidates] == ["a.chk", "b.chk"]
    assert [count for count, _ in progress] == [1, 2]
    assert all(Path(path).is_absolute() for _, path in progress)


def test_scan_does_not_change_working_directory(tmp_path: Path) -> None:
    source = tmp_path / "source"
    source.mkdir()
    (source / "one.chk").touch()
    before = Path.cwd()

    Scanner().scan(ScanRequest(source))

    assert Path.cwd() == before


def test_scan_visits_each_directory_once_when_symlink_cycle_exists(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    child = tmp_path / "child"
    child.mkdir()
    (tmp_path / "root.chk").touch()
    (child / "child.chk").touch()
    cycle = child / "loop-to-root"
    try:
        cycle.symlink_to(tmp_path, target_is_directory=True)
    except (OSError, NotImplementedError) as error:
        pytest.skip(f"directory symlink creation unavailable: {error}")

    visited: list[Path] = []
    original_iterdir = Path.iterdir

    def recording_iterdir(directory: Path):
        visited.append(directory.resolve())
        return original_iterdir(directory)

    monkeypatch.setattr(Path, "iterdir", recording_iterdir)

    candidates = Scanner().scan(ScanRequest(tmp_path))

    assert [candidate.file_name for candidate in candidates] == ["child.chk", "root.chk"]
    assert visited.count(tmp_path.resolve()) == 1
    assert visited.count(child.resolve()) == 1
    assert len(visited) == 2

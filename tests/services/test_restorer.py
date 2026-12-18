import os
from pathlib import Path

import pytest

from chkrestorer.domain import ConflictStrategy, FileStatus, RecoveryItem
from chkrestorer.services.restorer import Restorer


def _item(source: Path, target: Path) -> RecoveryItem:
    return RecoveryItem(source_path=source, target_path=target)


def test_restore_copies_recognized_extension_and_preserves_source(tmp_path: Path) -> None:
    source_dir = tmp_path / "source"
    output_dir = tmp_path / "recovered"
    source_dir.mkdir()
    source = source_dir / "fragment.chk"
    source.write_bytes(b"image data")
    target = output_dir / "fragment.jpg"
    item = _item(source, target)

    report = Restorer().restore([item], output_dir, ConflictStrategy.SKIP)

    assert target.read_bytes() == b"image data"
    assert source.read_bytes() == b"image data"
    assert source.exists()
    assert item.status is FileStatus.SUCCESS
    assert report.source_dir == source_dir.resolve()
    assert report.output_dir == output_dir.resolve()
    assert report.success_count == 1
    assert report.started_at is not None
    assert report.completed_at is not None
    assert report.duration_seconds >= 0


def test_skip_strategy_keeps_existing_target_unchanged(tmp_path: Path) -> None:
    source = tmp_path / "source.chk"
    source.write_bytes(b"new")
    output_dir = tmp_path / "out"
    output_dir.mkdir()
    target = output_dir / "source.jpg"
    target.write_bytes(b"existing")
    item = _item(source, target)

    report = Restorer().restore([item], output_dir, ConflictStrategy.SKIP)

    assert target.read_bytes() == b"existing"
    assert item.status is FileStatus.SKIPPED
    assert report.skipped_count == 1


def test_overwrite_strategy_replaces_target_only_when_requested(tmp_path: Path) -> None:
    source = tmp_path / "source.chk"
    source.write_bytes(b"new")
    output_dir = tmp_path / "out"
    output_dir.mkdir()
    target = output_dir / "source.jpg"
    target.write_bytes(b"existing")
    item = _item(source, target)

    Restorer().restore([item], output_dir, ConflictStrategy.OVERWRITE)

    assert target.read_bytes() == b"new"
    assert source.read_bytes() == b"new"
    assert item.status is FileStatus.SUCCESS


def test_rename_strategy_chooses_next_available_name(tmp_path: Path) -> None:
    source = tmp_path / "source.chk"
    source.write_bytes(b"new")
    output_dir = tmp_path / "out"
    output_dir.mkdir()
    target = output_dir / "source.jpg"
    target.write_bytes(b"existing")
    (output_dir / "source (1).jpg").write_bytes(b"also existing")
    item = _item(source, target)

    Restorer().restore([item], output_dir, ConflictStrategy.RENAME)

    assert target.read_bytes() == b"existing"
    assert (output_dir / "source (1).jpg").read_bytes() == b"also existing"
    assert (output_dir / "source (2).jpg").read_bytes() == b"new"
    assert item.target_path == output_dir / "source (2).jpg"
    assert item.status is FileStatus.SUCCESS


def test_invalid_target_extension_is_reported_without_writing(tmp_path: Path) -> None:
    source = tmp_path / "source.chk"
    source.write_bytes(b"source")
    output_dir = tmp_path / "out"
    item = _item(source, output_dir / "target")

    report = Restorer().restore([item], output_dir, ConflictStrategy.SKIP)

    assert item.status is FileStatus.FAILED
    assert "extension" in item.error.lower()
    assert report.failed_count == 1
    assert source.read_bytes() == b"source"
    assert not output_dir.exists()


def test_cancel_stops_scheduling_items_and_marks_remaining_cancelled(tmp_path: Path) -> None:
    output_dir = tmp_path / "out"
    items = []
    for index in range(3):
        source = tmp_path / f"{index}.chk"
        source.write_bytes(str(index).encode())
        items.append(_item(source, output_dir / f"{index}.jpg"))
    progress: list[tuple[int, str]] = []

    report = Restorer().restore(
        items,
        output_dir,
        ConflictStrategy.SKIP,
        progress=lambda count, path: progress.append((count, path)),
        cancel=lambda: len(progress) >= 1,
    )

    assert [item.status for item in items] == [
        FileStatus.SUCCESS,
        FileStatus.CANCELLED,
        FileStatus.CANCELLED,
    ]
    assert (output_dir / "0.jpg").read_bytes() == b"0"
    assert not (output_dir / "1.jpg").exists()
    assert report.success_count == 1
    assert report.cancelled_count == 2
    assert [count for count, _ in progress] == [1]


def test_copy_failure_is_recorded_and_preserves_source(tmp_path: Path) -> None:
    missing_source = tmp_path / "missing.chk"
    item = _item(missing_source, tmp_path / "out" / "missing.jpg")

    report = Restorer().restore([item], tmp_path / "out", ConflictStrategy.SKIP)

    assert item.status is FileStatus.FAILED
    assert "FileNotFoundError" in item.error
    assert str(missing_source) in item.error
    assert "missing.chk" in item.error
    assert report.failed_count == 1


def test_restore_rejects_target_outside_output_directory(tmp_path: Path) -> None:
    source = tmp_path / "source.chk"
    source.write_bytes(b"safe")
    output_dir = tmp_path / "out"
    item = _item(source, tmp_path / "escape.jpg")

    Restorer().restore([item], output_dir, ConflictStrategy.SKIP)

    assert item.status is FileStatus.FAILED
    assert "output directory" in item.error.lower()
    assert not (tmp_path / "escape.jpg").exists()
    assert source.read_bytes() == b"safe"


def test_restore_same_file_is_reported_without_overwriting_source(tmp_path: Path) -> None:
    source = tmp_path / "same.jpg"
    source.write_bytes(b"source")
    item = _item(source, source)

    Restorer().restore([item], source.parent, ConflictStrategy.OVERWRITE)

    assert item.status is FileStatus.FAILED
    assert "same file" in item.error.lower()
    assert source.read_bytes() == b"source"


def test_restore_publishes_when_hardlinks_are_unavailable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = tmp_path / "source.chk"
    source.write_bytes(b"source")
    output_dir = tmp_path / "out"
    item = _item(source, output_dir / "source.jpg")

    class PosixWithoutHardlinks:
        name = "posix"

        def __getattr__(self, name):
            return getattr(os, name)

        @staticmethod
        def link(*args, **kwargs):
            raise OSError("hard links are unavailable on this volume")

    monkeypatch.setattr("chkrestorer.services.restorer.os", PosixWithoutHardlinks())
    Restorer().restore([item], output_dir, ConflictStrategy.SKIP)

    assert item.status is FileStatus.SUCCESS
    assert item.target_path.read_bytes() == b"source"
    assert source.read_bytes() == b"source"
    assert list(output_dir.iterdir()) == [item.target_path]


@pytest.mark.parametrize("status", [
    FileStatus.SKIPPED,
    FileStatus.UNRECOGNIZED,
    FileStatus.CANCELLED,
])
def test_restore_does_not_process_premarked_items(tmp_path: Path, status: FileStatus) -> None:
    source = tmp_path / "source.chk"
    source.write_bytes(b"source")
    output_dir = tmp_path / "out"
    item = _item(source, output_dir / "source.jpg")
    item.status = status
    item.conflict_strategy = ConflictStrategy.RENAME
    item.error = "preserved metadata"

    Restorer().restore([item], output_dir, ConflictStrategy.OVERWRITE)

    assert item.status is status
    assert item.conflict_strategy is ConflictStrategy.RENAME
    assert item.error == "preserved metadata"
    assert not (output_dir / "source.jpg").exists()


def test_restore_accepts_long_valid_target_basename(tmp_path: Path) -> None:
    source = tmp_path / "source.chk"
    source.write_bytes(b"source")
    output_dir = tmp_path / "out"
    target = output_dir / ("a" * 245 + ".jpg")

    report = Restorer().restore([_item(source, target)], output_dir, ConflictStrategy.SKIP)

    assert report.success_count == 1
    assert target.read_bytes() == b"source"


def test_restore_uses_explicit_source_directory_for_empty_items(tmp_path: Path) -> None:
    report = Restorer().restore(
        [], tmp_path / "out", ConflictStrategy.SKIP, source_dir=tmp_path / "selected"
    )
    assert report.source_dir == (tmp_path / "selected").resolve()


def test_restore_does_not_overwrite_another_batch_source(tmp_path: Path) -> None:
    output_dir = tmp_path / "out"
    first_source = tmp_path / "first.chk"
    second_source = output_dir / "second.jpg"
    first_source.parent.mkdir(parents=True, exist_ok=True)
    output_dir.mkdir()
    first_source.write_bytes(b"first")
    second_source.write_bytes(b"second source")
    items = [
        _item(first_source, second_source),
        _item(second_source, output_dir / "second-copy.jpg"),
    ]

    Restorer().restore(items, output_dir, ConflictStrategy.OVERWRITE)

    assert items[0].status is FileStatus.FAILED
    assert items[1].status is FileStatus.FAILED
    assert second_source.read_bytes() == b"second source"


def test_restore_cleans_temporary_file_after_copy_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = tmp_path / "source.chk"
    source.write_bytes(b"source")
    output_dir = tmp_path / "out"
    item = _item(source, output_dir / "source.jpg")

    def fail_copy(*args, **kwargs):
        raise OSError("simulated copy failure")

    monkeypatch.setattr("chkrestorer.services.restorer.shutil.copy2", fail_copy)
    Restorer().restore([item], output_dir, ConflictStrategy.SKIP)

    assert item.status is FileStatus.FAILED
    assert "simulated copy failure" in item.error
    assert source.read_bytes() == b"source"
    assert list(output_dir.iterdir()) == []


def test_restore_rejects_output_root_equal_to_source_root(tmp_path: Path) -> None:
    source = tmp_path / "source.chk"
    source.write_bytes(b"source")
    item = _item(source, tmp_path / "copy.jpg")

    Restorer().restore([item], tmp_path, ConflictStrategy.SKIP)

    assert item.status is FileStatus.FAILED
    assert "output directory" in item.error.lower()
    assert source.read_bytes() == b"source"
    assert not (tmp_path / "copy.jpg").exists()

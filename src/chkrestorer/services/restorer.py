import os
import re
import shutil
import stat
import tempfile
from collections.abc import Callable, Sequence
from datetime import datetime
from pathlib import Path
from time import monotonic

from chkrestorer.domain import (
    ConflictStrategy,
    FileStatus,
    RecoveryItem,
    RecoveryReport,
)
from chkrestorer.i18n import gettext as _


class Restorer:
    def restore(
        self,
        items: Sequence[RecoveryItem],
        output_dir: Path,
        conflict: ConflictStrategy,
        progress: Callable[[int, str], None] | None = None,
        cancel: Callable[[], bool] | None = None,
        source_dir: Path | None = None,
    ) -> RecoveryReport:
        output_dir = output_dir.expanduser().resolve()
        started_at = datetime.now()
        started_clock = monotonic()
        report = RecoveryReport(
            source_dir=(source_dir.expanduser().resolve() if source_dir is not None else self._source_dir(items)),
            output_dir=output_dir,
            conflict_strategy=conflict,
            items=list(items),
            started_at=started_at,
        )

        batch_sources = {
            item.source_path.expanduser().resolve()
            for item in report.items
        }

        cancelled = False
        for index, item in enumerate(report.items):
            if item.status in {
                FileStatus.SKIPPED,
                FileStatus.UNRECOGNIZED,
                FileStatus.CANCELLED,
            }:
                continue
            item.conflict_strategy = conflict
            if cancelled or (cancel is not None and cancel()):
                cancelled = True
                item.status = FileStatus.CANCELLED
                item.error = None
                continue

            error_path = item.source_path
            try:
                source = item.source_path.expanduser().resolve()
                error_path = source
                if not source.is_file():
                    raise FileNotFoundError(_("Source is not a file: {path}").format(path=source))
                target = self._validate_target(item.target_path, output_dir)
                error_path = target
                if source == target:
                    raise ValueError(_("Target is the same file as source: {path}").format(path=source))
                try:
                    source.relative_to(output_dir)
                except ValueError:
                    pass
                else:
                    raise ValueError(
                        _("Source must be outside the output directory {output_dir}: {source}").format(
                            output_dir=output_dir, source=source
                        )
                    )
                if output_dir == report.source_dir:
                    raise ValueError(
                        _("Output directory must be independent from source directory: {path}").format(
                            path=output_dir
                        )
                    )

                target = self._resolve_conflict(target, conflict)
                error_path = target
                if conflict is ConflictStrategy.OVERWRITE and target in batch_sources:
                    raise ValueError(
                        _("Target is a source for another item; refusing to overwrite: {path}").format(
                            path=target
                        )
                    )
                item.target_path = target
                if conflict is ConflictStrategy.SKIP and target.exists():
                    item.status = FileStatus.SKIPPED
                    item.error = None
                else:
                    target.parent.mkdir(parents=True, exist_ok=True)
                    self._copy_atomically(source, target, overwrite=conflict is ConflictStrategy.OVERWRITE)
                    item.status = FileStatus.SUCCESS
                    item.error = None
            except Exception as error:  # noqa: BLE001 - each item becomes a report failure
                item.status = FileStatus.FAILED
                if isinstance(error, OSError) and getattr(error, "filename", None):
                    error_path = Path(error.filename)
                item.error = f"{type(error).__name__} at {error_path}: {error}"

            if progress is not None:
                progress(index + 1, str(item.target_path))

        report.completed_at = datetime.now()
        report.duration_seconds = max(0.0, monotonic() - started_clock)
        return report

    @staticmethod
    def _source_dir(items: Sequence[RecoveryItem]) -> Path:
        sources = [item.source_path.expanduser().resolve() for item in items]
        if not sources:
            return Path.cwd().resolve()
        if len(sources) == 1:
            return sources[0].parent
        try:
            common = Path(os.path.commonpath([str(source.parent) for source in sources]))
            return common
        except ValueError:
            return sources[0].parent

    @staticmethod
    def _validate_target(target: Path, output_dir: Path) -> Path:
        normalized = target.expanduser().resolve()
        try:
            normalized.relative_to(output_dir)
        except ValueError as error:
            raise ValueError(
                _("Target must be within the output directory {output_dir}: {target}").format(
                    output_dir=output_dir, target=normalized
                )
            ) from error
        if re.fullmatch(r"\.[A-Za-z0-9][A-Za-z0-9._+-]*", normalized.suffix) is None:
            raise ValueError(_("Target must have a valid file extension: {target}").format(target=normalized))
        return normalized

    @staticmethod
    def _resolve_conflict(target: Path, conflict: ConflictStrategy) -> Path:
        if not target.exists() or conflict is not ConflictStrategy.RENAME:
            return target
        index = 1
        while True:
            candidate = target.with_name(f"{target.stem} ({index}){target.suffix}")
            if not candidate.exists():
                return candidate
            index += 1

    @staticmethod
    def _copy_atomically(source: Path, target: Path, overwrite: bool) -> None:
        descriptor, temporary_name = tempfile.mkstemp(
            prefix=".chkrestorer-", suffix=".tmp", dir=target.parent
        )
        os.close(descriptor)
        temporary = Path(temporary_name)
        try:
            shutil.copy2(source, temporary)
            if overwrite:
                os.replace(temporary, target)
            else:
                Restorer._publish_without_overwrite(temporary, target)
        finally:
            try:
                temporary.unlink()
            except FileNotFoundError:
                pass

    @staticmethod
    def _publish_without_overwrite(temporary: Path, target: Path) -> None:
        """Publish a completed copy without replacing an existing target.

        Windows rename fails when the destination exists, so it provides the
        atomic no-clobber operation needed on volumes where hard links are
        unavailable. POSIX hard links provide the same claim operation. The
        final fallback claims the destination with O_EXCL and copies the
        already-complete temporary file into it.
        """
        if os.name == "nt":
            os.rename(temporary, target)
            return

        try:
            os.link(temporary, target)
        except OSError:
            try:
                mode = stat.S_IMODE(temporary.stat().st_mode)
                descriptor = os.open(
                    target,
                    os.O_WRONLY | os.O_CREAT | os.O_EXCL,
                    mode,
                )
                try:
                    with temporary.open("rb") as source, os.fdopen(descriptor, "wb") as destination:
                        descriptor = -1
                        shutil.copyfileobj(source, destination)
                    shutil.copystat(temporary, target)
                except Exception:
                    if descriptor != -1:
                        os.close(descriptor)
                    try:
                        target.unlink()
                    except FileNotFoundError:
                        pass
                    raise
            except Exception as fallback_error:
                raise OSError(_("Unable to publish {target}").format(target=target)) from fallback_error

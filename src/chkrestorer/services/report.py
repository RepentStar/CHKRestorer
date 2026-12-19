import json
import os
import tempfile
from pathlib import Path

from chkrestorer.domain import FileStatus, RecoveryReport
from chkrestorer.i18n import get_language
from chkrestorer.i18n import gettext as _


class ReportService:
    @staticmethod
    def render_json(report: RecoveryReport) -> str:
        payload = report.to_dict()
        payload["locale"] = get_language()
        return json.dumps(payload, ensure_ascii=False, indent=2) + "\n"

    @staticmethod
    def render_text(report: RecoveryReport) -> str:
        lines = [
            _("Recovery report"),
            f"{_('source_dir')}: {report.source_dir}",
            f"{_('output_dir')}: {report.output_dir}",
            f"{_('conflict_strategy')}: {report.conflict_strategy.value}",
            f"{_('started_at')}: {report.started_at.isoformat()}",
            f"{_('completed_at')}: {report.completed_at.isoformat() if report.completed_at else ''}",
            f"{_('duration_seconds')}: {report.duration_seconds:.6f}",
            f"{_('counts')}:",
        ]
        lines.extend(
            f"  {_({'total': 'total', 'success': 'success', 'skipped': 'skipped', 'failed': 'failed', 'cancelled': 'cancelled', 'pending': 'pending'}[name])}: {count}"
            for name, count in report.to_dict()["counts"].items()
        )
        lines.append(f"{_('items')}:")
        if not report.items:
            lines.append(f"  ({_('none')})")
        for item in report.items:
            lines.extend(
                [
                    f"  - {_('source')}: {item.source_path}",
                    f"    {_('target')}: {item.target_path}",
                    f"    {_('conflict_strategy')}: {_({'skip': 'skip', 'rename': 'rename', 'overwrite': 'overwrite'}[item.conflict_strategy.value])}",
                    f"    {_('status')}: {_({status.value: status.value for status in FileStatus}[item.status.value])}",
                    f"    {_('error')}: {item.error or ''}",
                ]
            )
        return "\n".join(lines) + "\n"

    @staticmethod
    def render_summary(report: RecoveryReport) -> str:
        unrecognized = report.count(FileStatus.UNRECOGNIZED)
        lines = [
            f"{_('Restored')}: {report.success_count}/{report.total_count}",
            f"{_('Skipped')}: {report.skipped_count}",
            f"{_('Unrecognized')}: {unrecognized}",
            f"{_('Failed')}: {report.failed_count}",
        ]
        return "\n".join(lines) + "\n"

    def write_json(
        self, report: RecoveryReport, destination: Path, *, overwrite: bool = False
    ) -> Path:
        return self._write(report, destination, self.render_json(report), overwrite)

    def write_text(
        self, report: RecoveryReport, destination: Path, *, overwrite: bool = False
    ) -> Path:
        return self._write(report, destination, self.render_text(report), overwrite)

    def write_run_reports(self, report: RecoveryReport, directory: Path) -> tuple[Path, Path]:
        """Write one nonclobbering JSON/text pair for a completed restore run."""
        stamp = report.started_at.strftime("%Y%m%d-%H%M%S-%f")
        base = directory.expanduser() / f"restore-{stamp}"
        index = 0
        while True:
            suffix = f" ({index})" if index else ""
            json_path = base.with_name(base.name + suffix).with_suffix(".json")
            text_path = base.with_name(base.name + suffix).with_suffix(".txt")
            if not json_path.exists() and not text_path.exists():
                break
            index += 1
        return (
            self.write_json(report, json_path),
            self.write_text(report, text_path),
        )

    @staticmethod
    def _write(
        report: RecoveryReport, destination: Path, content: str, overwrite: bool
    ) -> Path:
        requested = destination.expanduser()
        if not requested.name:
            raise ValueError(_("Report destination must name a file"))
        destination = requested.parent.resolve() / requested.name
        source_paths = {item.source_path.expanduser().resolve() for item in report.items}

        def protect_source(path: Path) -> None:
            if path.resolve() in source_paths:
                raise ValueError(
                    _("Refusing to overwrite a recovery source: {path}").format(path=path)
                )

        destination.parent.mkdir(parents=True, exist_ok=True)
        protect_source(destination)

        if overwrite:
            if destination.is_symlink():
                raise ValueError(
                    _("Refusing to overwrite a report symlink: {path}").format(
                        path=destination
                    )
                )
            descriptor, temporary_name = tempfile.mkstemp(
                prefix=".chkrestorer-report-", suffix=".tmp", dir=destination.parent
            )
            temporary = Path(temporary_name)
            try:
                with os.fdopen(descriptor, "w", encoding="utf-8", newline="") as stream:
                    stream.write(content)
                    stream.flush()
                    os.fsync(stream.fileno())
                os.replace(temporary, destination)
            finally:
                try:
                    temporary.unlink()
                except FileNotFoundError:
                    pass
            return destination

        candidate = destination
        index = 0
        while True:
            protect_source(candidate)
            created = False
            try:
                with candidate.open("x", encoding="utf-8", newline="") as stream:
                    created = True
                    stream.write(content)
                    stream.flush()
                    os.fsync(stream.fileno())
                return candidate
            except FileExistsError:
                index += 1
                candidate = destination.with_name(
                    f"{destination.stem} ({index}){destination.suffix}"
                )
            except Exception:
                if created:
                    candidate.unlink(missing_ok=True)
                raise

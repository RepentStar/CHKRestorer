from datetime import datetime
import importlib.util
from pathlib import Path
import sys

import rich

def _load_src_package(name, path):
    """Load a src package under the already imported legacy namespace."""
    spec = importlib.util.spec_from_file_location(
        name,
        path / "__init__.py",
        submodule_search_locations=[str(path)],
    )
    if spec is None or spec.loader is None:
        raise ImportError(f"Unable to load {name} from {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


_src_package = Path(__file__).resolve().parents[1] / "src" / "chkrestorer"
try:
    from chkrestorer.domain import (
        ConflictStrategy,
        FileCandidate,
        RecoveryItem,
        RecoveryReport,
        ScanRequest,
    )
except ModuleNotFoundError as error:
    if error.name != "chkrestorer.domain":
        raise
    _load_src_package("chkrestorer.domain", _src_package / "domain")
    _load_src_package("chkrestorer.services", _src_package / "services")

from chkrestorer.domain import (
    ConflictStrategy,
    FileCandidate,
    RecoveryItem,
    RecoveryReport,
    ScanRequest,
)
from chkrestorer.services import Detector, Restorer, Scanner


class CHKRestorer:
    def __init__(self, path=None, debug=False):
        self.console = rich.get_console()
        self.path = Path(path) if path is not None else None
        self.debug = debug
        self.scanner = Scanner()
        self.detector = Detector()
        self.restorer = Restorer()

    def _get_files(self, path):
        return [
            str(candidate.source_path)
            for candidate in self.scanner.scan(ScanRequest(Path(path)))
        ]

    def _check_type(self, files):
        result = []
        for file in files:
            path = Path(file)
            metadata = path.stat()
            candidate = FileCandidate(
                source_path=path,
                file_name=path.name,
                size_bytes=metadata.st_size,
                modified_at=datetime.fromtimestamp(metadata.st_mtime),
                scan_order=len(result),
            )
            result.append((path.name, self.detector.detect(candidate).extension))
        return result

    def execute(self) -> RecoveryReport:
        """Copy recognized fragments to a recovered subdirectory."""
        source_dir = self._source_path()
        output_dir = source_dir / "recovered"
        candidates = self.scanner.scan(
            ScanRequest(source_dir, excluded_dir=output_dir)
        )
        detected = [(candidate, self.detector.detect(candidate)) for candidate in candidates]
        invalid_files = [candidate.file_name for candidate, result in detected if not result.extension]
        items = []
        for candidate, result in detected:
            target = output_dir / candidate.source_path.relative_to(source_dir)
            if result.extension:
                items.append(
                    RecoveryItem(
                        source_path=candidate.source_path,
                        target_path=target.with_suffix("." + result.extension),
                        conflict_strategy=ConflictStrategy.SKIP,
                    )
                )
            else:
                items.append(
                    RecoveryItem(
                        source_path=candidate.source_path,
                        target_path=target,
                        conflict_strategy=ConflictStrategy.SKIP,
                        status=result.status,
                        error=result.explanation,
                    )
                )
        report = self.restorer.restore(
            items,
            output_dir,
            ConflictStrategy.SKIP,
            source_dir=source_dir,
        )
        self.console.log(f"Copied files: {report.success_count}", style="yellow")
        self.console.log(f"Unrecognized files: {invalid_files}", style="bold red")
        self.console.log("Done!", style="green")
        return report

    def _source_path(self) -> Path:
        if self.path is not None:
            return self.path.expanduser().resolve()
        for argument in sys.argv[1:]:
            candidate = Path(argument).expanduser()
            if candidate.is_dir():
                return candidate.resolve()
        return Path.cwd().resolve()

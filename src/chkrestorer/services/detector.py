from collections.abc import Callable, Iterable

import filetype

from chkrestorer.domain import DetectionResult, FileCandidate
from chkrestorer.i18n import gettext as _


class Detector:
    def detect(self, candidate: FileCandidate) -> DetectionResult:
        try:
            kind = filetype.guess(str(candidate.source_path))
        except OSError as error:
            return DetectionResult(
                candidate=candidate,
                recognizer="filetype",
                explanation=_("Unable to read file for type detection: {error}").format(error=error),
            )

        if kind is None:
            return DetectionResult(
                candidate=candidate,
                recognizer="filetype",
                explanation=_("filetype could not recognize this file"),
            )

        extension = kind.extension
        mime_type = kind.mime
        return DetectionResult(
            candidate=candidate,
            extension=extension,
            mime_type=mime_type,
            recognizer="filetype",
            confidence=1.0,
            explanation=_("Recognized as {mime_type} (.{extension}) by filetype").format(
                mime_type=mime_type, extension=extension
            ),
        )

    def detect_many(
        self,
        candidates: Iterable[FileCandidate],
        progress: Callable[[int, str], None] | None = None,
        cancel: Callable[[], bool] | None = None,
    ) -> list[DetectionResult]:
        results: list[DetectionResult] = []
        for candidate in candidates:
            if cancel is not None and cancel():
                break
            results.append(self.detect(candidate))
            if progress is not None:
                progress(len(results), str(candidate.source_path))
        return results

import pytest


def test_chinese_catalog_translates_and_falls_back_to_english() -> None:
    from chkrestorer.i18n import gettext, set_language

    try:
        assert set_language("zh-CN") == "zh_CN"
        assert gettext("Scan") == "扫描"
        assert gettext("Conflict") == "冲突处理"
        assert gettext("Not in catalog") == "Not in catalog"
    finally:
        set_language("en")


def test_language_selection_uses_environment_then_system_fallback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from chkrestorer.i18n import get_language, set_language

    monkeypatch.setenv("CHKRESTORER_LANG", "zh_CN.UTF-8")
    assert set_language() == "zh_CN"
    assert get_language() == "zh_CN"


def test_unsupported_language_falls_back_to_english() -> None:
    from chkrestorer.i18n import get_language, set_language

    assert set_language("fr_FR") == "en"
    assert get_language() == "en"


def test_plural_translation_uses_locale_catalog() -> None:
    from chkrestorer.i18n import ngettext, set_language

    try:
        set_language("zh_CN")
        assert ngettext("{count} file", "{count} files", 2).format(count=2) == "2 个文件"
    finally:
        set_language("en")

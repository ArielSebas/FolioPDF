from __future__ import annotations

from hypothesis import given
from hypothesis import strategies as st

from domain.recent_files import (
    MAX_RECENT_FILES,
    normalize_recent_path,
    register_recent,
    remove_recent,
    sanitize_recent,
)

_NAMES = st.text(alphabet="abcdefABCDEF", min_size=1, max_size=6)
_PATHS = st.builds(lambda folder, name: f"C:\\{folder}\\{name}.pdf", _NAMES, _NAMES)


def test_most_recent_goes_first() -> None:
    entries = register_recent(register_recent((), r"C:\a.pdf"), r"C:\b.pdf")
    assert entries == (r"C:\b.pdf", r"C:\a.pdf")


def test_limit_is_ten_and_drops_the_oldest() -> None:
    entries: tuple[str, ...] = ()
    for number in range(15):
        entries = register_recent(entries, rf"C:\docs\f{number}.pdf")
    assert len(entries) == MAX_RECENT_FILES == 10
    assert entries[0] == r"C:\docs\f14.pdf"
    assert entries[-1] == r"C:\docs\f5.pdf"


def test_duplicates_ignore_case_and_normalization_and_move_to_front() -> None:
    entries = register_recent((r"C:\a.pdf", r"C:\Docs\B.PDF"), r"c:\docs\.\..\docs\b.pdf")
    assert [e.lower() for e in entries] == [r"c:\docs\b.pdf", r"c:\a.pdf"]
    assert len(entries) == 2


def test_invalid_entries_are_discarded() -> None:
    raw = [None, 5, "", "relativa.pdf", r"C:\a.txt", r"C:\x|y.pdf", r"C:\NUL.pdf", r"C:\ok.pdf"]
    assert sanitize_recent(raw) == (r"C:\ok.pdf",)
    assert normalize_recent_path(r"C:\\") is None


def test_registering_an_invalid_path_changes_nothing() -> None:
    assert register_recent((r"C:\a.pdf",), "nada") == (r"C:\a.pdf",)


def test_remove_specific_entry_case_insensitive() -> None:
    assert remove_recent((r"C:\a.pdf", r"C:\b.pdf"), r"c:\A.PDF") == (r"C:\b.pdf",)
    assert remove_recent((r"C:\a.pdf",), r"C:\zzz.pdf") == (r"C:\a.pdf",)


@given(st.lists(_PATHS, max_size=40))
def test_property_never_exceeds_limit_and_has_no_duplicates(paths: list[str]) -> None:
    entries: tuple[str, ...] = ()
    for path in paths:
        entries = register_recent(entries, path)
        assert len(entries) <= MAX_RECENT_FILES
        assert entries[0].lower() == path.lower()
        assert len({e.lower() for e in entries}) == len(entries)

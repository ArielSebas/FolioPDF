from __future__ import annotations

import logging
from pathlib import Path

import pytest

from application.ports.ocr_engine import OcrUnavailableReason
from domain.config import AppConfig
from domain.errors import OcrPageError, OperationCancelledError
from infrastructure.files.atomic_file_store import AtomicFileStore
from infrastructure.ocr.tesseract_adapter import TSV_COLUMNS, TesseractOcrAdapter, parse_tsv
from tests.support.fakes import (
    CountdownToken,
    FakeClock,
    FakeSleeper,
    FakeSubprocessRunner,
    ProcessScript,
)

HEADER = "\t".join(TSV_COLUMNS)


def tsv_row(level: int, left: int, top: int, width: int, height: int, text: str, conf: str = "96") -> str:
    return "\t".join(["%d" % level, "1", "1", "1", "1", "1", str(left), str(top), str(width), str(height), conf, text])


SAMPLE_TSV = "\n".join(
    [
        HEADER,
        tsv_row(1, 0, 0, 2480, 600, "", "-1"),
        tsv_row(4, 300, 400, 900, 120, "", "-1"),
        tsv_row(5, 300, 400, 400, 120, "Hola"),
        tsv_row(5, 760, 400, 440, 120, "mundo"),
        tsv_row(5, 1300, 400, 100, 120, "   "),
        "",
    ]
)


class CancelAt:
    """Token que se cancela cuando el reloj falso alcanza ``at`` segundos."""

    def __init__(self, clock: FakeClock, at: float) -> None:
        self._clock = clock
        self._at = at

    def is_cancelled(self) -> bool:
        return self._clock.monotonic() >= self._at

    def raise_if_cancelled(self) -> None:
        if self.is_cancelled():
            raise OperationCancelledError


class NeverCancelled:
    def is_cancelled(self) -> bool:
        return False

    def raise_if_cancelled(self) -> None:
        return None


class Env:
    def __init__(self, base: Path, scripts: list[ProcessScript] | None = None, **config: object) -> None:
        self.base = base
        self.clock = FakeClock()
        self.sleeper = FakeSleeper(self.clock)
        self.runner = FakeSubprocessRunner(self.clock, scripts or [ProcessScript(stdout=SAMPLE_TSV.encode())])
        self.exe = base / "tesseract portátil ñ" / "tesseract.exe"
        self.tessdata = self.exe.parent / "tessdata"
        self.tessdata.mkdir(parents=True)
        self.exe.write_bytes(b"MZ")
        (self.tessdata / "spa.traineddata").write_bytes(b"datos")
        (self.tessdata / "eng.traineddata").write_bytes(b"datos")
        self.config = AppConfig(
            tesseract_path=str(self.exe), tessdata_dir=str(self.tessdata), **config  # type: ignore[arg-type]
        )
        self.files = AtomicFileStore(
            self.config,
            self.clock,
            self.sleeper,
            journal_path=base / "datos" / "journal.json",
            tmp_dir=base / "datos" / "tmp",
        )
        self.adapter = self.build(self.config)

    def build(self, config: AppConfig) -> TesseractOcrAdapter:
        return TesseractOcrAdapter(config, self.runner, self.clock, self.sleeper, self.files)

    def recognize(self, token: object = None, timeout_s: float = 120.0, page_index: int = 4) -> object:
        return self.adapter.recognize_page(
            b"PNGDATA", page_index, 300, "spa+eng", timeout_s, token or NeverCancelled()  # type: ignore[arg-type]
        )


@pytest.fixture
def base(tmp_path: Path) -> Path:
    folder = tmp_path / "Programa con espacios áéí"
    folder.mkdir()
    return folder


# --- check_availability --------------------------------------------------------------------


def test_available_when_binary_and_languages_exist(base: Path) -> None:
    env = Env(base)
    result = env.adapter.check_availability(2.0)
    assert result.available is True and result.reason is None
    assert env.runner.calls == [[str(env.exe), "--version"]]


def test_binary_not_configured_or_missing(base: Path) -> None:
    env = Env(base)
    unconfigured = env.build(AppConfig())
    assert unconfigured.check_availability(2.0).reason is OcrUnavailableReason.NOT_INSTALLED
    env.exe.unlink()
    result = env.adapter.check_availability(2.0)
    assert (result.available, result.reason) == (False, OcrUnavailableReason.NOT_INSTALLED)
    assert env.runner.calls == []


@pytest.mark.parametrize("missing", ["spa", "eng"])
def test_language_data_absent(base: Path, missing: str) -> None:
    env = Env(base)
    (env.tessdata / f"{missing}.traineddata").unlink()
    result = env.adapter.check_availability(2.0)
    assert (result.available, result.reason) == (False, OcrUnavailableReason.LANGUAGE_MISSING)
    assert env.runner.calls == []


@pytest.mark.parametrize("language", ["spa", "eng"])
def test_language_data_of_size_zero(base: Path, language: str) -> None:
    env = Env(base)
    (env.tessdata / f"{language}.traineddata").write_bytes(b"")
    assert env.adapter.check_availability(2.0).reason is OcrUnavailableReason.LANGUAGE_MISSING


def test_default_tessdata_folder_is_next_to_binary(base: Path) -> None:
    env = Env(base)
    adapter = env.build(AppConfig(tesseract_path=str(env.exe)))
    assert adapter.check_availability(2.0).available is True
    (env.tessdata / "spa.traineddata").unlink()
    assert adapter.check_availability(2.0).reason is OcrUnavailableReason.LANGUAGE_MISSING


def test_check_exceeding_timeout_is_reported_and_process_stopped(base: Path) -> None:
    env = Env(base, [ProcessScript(duration_s=30.0)])
    result = env.adapter.check_availability(2.0)
    assert (result.available, result.reason) == (False, OcrUnavailableReason.CHECK_TIMEOUT)
    assert env.runner.handles[0].terminated
    assert 2.0 - 1e-6 <= env.clock.monotonic() < 3.0  # el plazo se mide con el reloj inyectado


def test_check_within_timeout_is_available(base: Path) -> None:
    env = Env(base, [ProcessScript(duration_s=1.5)])
    assert env.adapter.check_availability(2.0).available is True


def test_check_with_nonzero_exit_fails(base: Path) -> None:
    env = Env(base, [ProcessScript(exit_code=1)])
    assert env.adapter.check_availability(2.0).reason is OcrUnavailableReason.CHECK_FAILED


def test_check_when_process_cannot_start(base: Path) -> None:
    env = Env(base)

    class Failing:
        def start(self, argv: object, *, cwd: object) -> object:
            raise PermissionError("no ejecutable")

    adapter = TesseractOcrAdapter(env.config, Failing(), env.clock, env.sleeper, env.files)  # type: ignore[arg-type]
    assert adapter.check_availability(2.0).reason is OcrUnavailableReason.CHECK_FAILED


# --- recognize_page ------------------------------------------------------------------------


def test_recognize_builds_argument_list_and_parses_words(base: Path) -> None:
    env = Env(base)
    result = env.recognize()
    argv = env.runner.calls[0]
    assert isinstance(argv, list) and all(isinstance(a, str) for a in argv)
    png = argv[1]
    assert argv == [
        str(env.exe),
        png,
        "stdout",
        "-l",
        "spa+eng",
        "--dpi",
        "300",
        "--tessdata-dir",
        str(env.tessdata),
        "tsv",
    ]
    assert " " in str(env.exe) and " " in str(env.tessdata)  # rutas con espacios: un solo elemento
    assert env.runner.cwds == [None]
    assert result.page_index == 4 and result.dpi == 300  # type: ignore[attr-defined]
    words = result.words  # type: ignore[attr-defined]
    assert [w.text for w in words] == ["Hola", "mundo"]
    assert (words[0].box_px.left, words[0].box_px.top) == (300, 400)
    assert (words[0].box_px.right, words[0].box_px.bottom) == (700, 520)


def test_recognize_removes_temporary_image(base: Path) -> None:
    env = Env(base)
    env.recognize()
    assert not Path(env.runner.calls[0][1]).exists()


def test_recognize_nonzero_exit_code_raises_page_error(base: Path) -> None:
    env = Env(base, [ProcessScript(exit_code=3, stderr=b"TEXTO-SECRETO-DEL-DOCUMENTO")])
    with pytest.raises(OcrPageError) as info:
        env.recognize(page_index=6)
    assert info.value.page == 7
    assert "3" in info.value.cause
    assert "SECRETO" not in info.value.cause
    assert not Path(env.runner.calls[0][1]).exists()


def test_recognize_timeout_terminates_process_and_raises_page_error(base: Path) -> None:
    env = Env(base, [ProcessScript(duration_s=500.0, terminate_delay_s=0.0)])
    with pytest.raises(OcrPageError) as info:
        env.recognize(timeout_s=10.0)
    assert "tiempo agotado" in info.value.cause
    handle = env.runner.handles[0]
    assert handle.terminated and not handle.killed
    assert 10.0 - 1e-6 <= env.clock.monotonic() < 11.0


def test_recognize_timeout_kills_process_that_ignores_terminate(base: Path) -> None:
    env = Env(base, [ProcessScript(duration_s=500.0, terminate_delay_s=None)])
    with pytest.raises(OcrPageError):
        env.recognize(timeout_s=10.0)
    handle = env.runner.handles[0]
    assert handle.terminated and handle.killed
    assert 15.0 - 1e-6 <= env.clock.monotonic() < 16.0  # 10 s de plazo + 5 s de gracia


def test_recognize_malformed_output_raises_page_error(base: Path) -> None:
    env = Env(base, [ProcessScript(stdout=b"esto no es tsv")])
    with pytest.raises(OcrPageError) as info:
        env.recognize()
    assert "no válida" in info.value.cause


@pytest.mark.parametrize("languages", ["spa+eng; calc", "spa eng", "", "spa+", "../x"])
def test_recognize_rejects_unsafe_language_argument(base: Path, languages: str) -> None:
    env = Env(base)
    with pytest.raises(OcrPageError):
        env.adapter.recognize_page(b"x", 0, 300, languages, 10.0, NeverCancelled())
    assert env.runner.calls == []


def test_recognize_without_binary_raises_page_error(base: Path) -> None:
    env = Env(base)
    env.exe.unlink()
    with pytest.raises(OcrPageError):
        env.recognize()
    assert env.runner.calls == []


def test_recognize_does_not_start_process_when_already_cancelled(base: Path) -> None:
    env = Env(base)
    with pytest.raises(OperationCancelledError):
        env.recognize(token=CountdownToken(0))
    assert env.runner.calls == []


def test_logs_page_and_cause_without_document_content(
    base: Path, caplog: pytest.LogCaptureFixture
) -> None:
    env = Env(base, [ProcessScript(exit_code=2, stderr=b"TEXTO-SECRETO-DEL-DOCUMENTO")])
    with caplog.at_level(logging.WARNING, logger="foliopdf.ocr"):
        with pytest.raises(OcrPageError):
            env.recognize(page_index=0)
    assert "página 1" in caplog.text and "SECRETO" not in caplog.text


# --- Cancelación escalonada -----------------------------------------------------------------


def test_cancel_terminates_and_does_not_kill_if_process_exits_within_grace(base: Path) -> None:
    env = Env(base, [ProcessScript(duration_s=500.0, terminate_delay_s=2.0)])
    with pytest.raises(OperationCancelledError):
        env.recognize(token=CancelAt(env.clock, 3.0))
    handle = env.runner.handles[0]
    assert handle.terminated and not handle.killed
    assert not Path(env.runner.calls[0][1]).exists()


def test_cancel_kills_process_that_outlives_grace_period(base: Path) -> None:
    env = Env(base, [ProcessScript(duration_s=500.0, terminate_delay_s=8.0)])
    with pytest.raises(OperationCancelledError):
        env.recognize(token=CancelAt(env.clock, 3.0))
    handle = env.runner.handles[0]
    assert handle.terminated and handle.killed
    assert 8.0 - 1e-6 <= env.clock.monotonic() < 9.0  # cancelación a 3 s + 5 s de gracia


def test_cancel_kills_process_that_ignores_terminate(base: Path) -> None:
    env = Env(base, [ProcessScript(duration_s=500.0, terminate_delay_s=None)])
    with pytest.raises(OperationCancelledError):
        env.recognize(token=CancelAt(env.clock, 1.0))
    assert env.runner.handles[0].killed


def test_grace_period_comes_from_config(base: Path) -> None:
    env = Env(base, [ProcessScript(duration_s=500.0, terminate_delay_s=None)], terminate_grace_s=1.0)
    with pytest.raises(OperationCancelledError):
        env.recognize(token=CancelAt(env.clock, 2.0))
    assert 3.0 - 1e-6 <= env.clock.monotonic() < 3.5


# --- parse_tsv ------------------------------------------------------------------------------


def test_parse_tsv_keeps_only_non_empty_words() -> None:
    words = parse_tsv(SAMPLE_TSV).words
    assert [w.text for w in words] == ["Hola", "mundo"]
    assert (words[1].box_px.left, words[1].box_px.right) == (760, 1200)


def test_parse_tsv_header_only_returns_no_words() -> None:
    parsed = parse_tsv(HEADER + "\n")
    assert parsed.words == () and parsed.lines == ()


def test_parse_tsv_accepts_windows_line_endings() -> None:
    text = "\r\n".join([HEADER, tsv_row(5, 10, 20, 30, 40, "áéñ")]) + "\r\n"
    parsed = parse_tsv(text)
    assert [w.text for w in parsed.words] == ["áéñ"]
    assert [line.text for line in parsed.lines] == ["áéñ"]


@pytest.mark.parametrize(
    "text",
    [
        "",
        "level\tpage_num",
        HEADER + "\n5\t1\t1",
        HEADER + "\n" + tsv_row(5, 10, 20, -5, 40, "x"),
        HEADER + "\n" + tsv_row(5, 10, 20, 30, 0, "x"),
        HEADER + "\n" + tsv_row(5, -1, 20, 30, 40, "x"),
        HEADER + "\n" + "\t".join(["x"] * 12),
    ],
)
def test_parse_tsv_rejects_malformed_output(text: str) -> None:
    with pytest.raises(ValueError):
        parse_tsv(text)


def full_row(
    block: int, par: int, line: int, word: int, left: int, top: int, width: int, height: int, text: str
) -> str:
    return "\t".join(
        ["5", "1", str(block), str(par), str(line), str(word)]
        + [str(left), str(top), str(width), str(height), "96", text]
    )


def test_parse_tsv_groups_words_into_lines_with_spaces_and_union_box() -> None:
    parsed = parse_tsv(SAMPLE_TSV)
    assert [line.text for line in parsed.lines] == ["Hola mundo"]
    box = parsed.lines[0].box_px
    assert (box.left, box.top, box.right, box.bottom) == (300, 400, 1200, 520)


def test_parse_tsv_separates_blocks_paragraphs_and_lines() -> None:
    text = "\n".join(
        [
            HEADER,
            full_row(1, 1, 1, 1, 100, 100, 200, 50, "Ministerio"),
            full_row(1, 1, 1, 2, 320, 110, 60, 60, "de"),
            full_row(1, 1, 2, 1, 100, 200, 300, 50, "Educación"),
            full_row(1, 2, 1, 1, 100, 400, 80, 40, "Párrafo"),
            full_row(2, 1, 1, 1, 900, 120, 90, 45, "Bloque"),
            full_row(2, 1, 1, 2, 1000, 120, 40, 45, "dos"),
            full_row(2, 1, 1, 3, 1050, 120, 10, 45, "   "),
            "",
        ]
    )
    parsed = parse_tsv(text)
    assert [line.text for line in parsed.lines] == [
        "Ministerio de",
        "Educación",
        "Párrafo",
        "Bloque dos",
    ]
    assert [w.text for w in parsed.words] == [
        "Ministerio", "de", "Educación", "Párrafo", "Bloque", "dos"
    ]
    first = parsed.lines[0].box_px
    assert (first.left, first.top, first.right, first.bottom) == (100, 100, 380, 170)
    last = parsed.lines[3].box_px
    assert (last.left, last.top, last.right, last.bottom) == (900, 120, 1040, 165)


def test_parse_tsv_same_line_number_in_different_blocks_is_not_merged() -> None:
    text = "\n".join(
        [
            HEADER,
            full_row(1, 1, 1, 1, 100, 100, 50, 40, "uno"),
            full_row(2, 1, 1, 1, 900, 100, 50, 40, "dos"),
            "",
        ]
    )
    assert [line.text for line in parse_tsv(text).lines] == ["uno", "dos"]


def test_recognize_page_returns_lines_next_to_words(base: Path) -> None:
    result = Env(base).recognize()
    assert [line.text for line in result.lines] == ["Hola mundo"]  # type: ignore[attr-defined]


# --- Procesos hijos ante fallos inesperados ----------------------------------------------------------


def test_unexpected_failure_while_waiting_stops_the_child_process(base: Path) -> None:
    env = Env(base, [ProcessScript(duration_s=500.0, terminate_delay_s=1.0)])
    runner = env.runner
    original_start = runner.start

    def start(argv, *, cwd):  # type: ignore[no-untyped-def]
        handle = original_start(argv, cwd=cwd)

        def broken(input: bytes | None, timeout_s: float) -> tuple[bytes, bytes]:
            if not handle.terminated:
                raise RuntimeError("fallo inesperado de las tuberías")
            return b"", b""

        handle.communicate = broken  # type: ignore[method-assign]
        return handle

    runner.start = start  # type: ignore[method-assign]
    with pytest.raises(RuntimeError):
        env.recognize()
    handle = runner.handles[0]
    assert handle.terminated  # Tesseract no queda ejecutándose
    assert not Path(runner.calls[0][1]).exists()  # y el PNG temporal se borró


def test_failure_after_the_process_already_finished_does_not_try_to_stop_it(base: Path) -> None:
    env = Env(base, [ProcessScript(duration_s=0.0)])
    original_start = env.runner.start

    def start(argv, *, cwd):  # type: ignore[no-untyped-def]
        handle = original_start(argv, cwd=cwd)

        def broken(input: bytes | None, timeout_s: float) -> tuple[bytes, bytes]:
            raise OSError("tubería rota")

        handle.communicate = broken  # type: ignore[method-assign]
        return handle

    env.runner.start = start  # type: ignore[method-assign]
    with pytest.raises(OcrPageError):
        env.recognize()
    assert not env.runner.handles[0].terminated


def test_tesseract_receives_only_the_generated_temp_png_and_fixed_options(base: Path) -> None:
    env = Env(base)
    env.recognize()
    argv = env.runner.calls[0]
    assert argv[0] == str(env.exe)
    assert Path(argv[1]).name.startswith("ocr-") and Path(argv[1]).suffix == ".png"
    assert not Path(argv[1]).name.startswith("-")
    assert argv[2:] == ["stdout", "-l", "spa+eng", "--dpi", "300", "--tessdata-dir", str(env.tessdata), "tsv"]
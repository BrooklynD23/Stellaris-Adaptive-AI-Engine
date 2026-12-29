"""The M0 ON/OFF answer: a mod that never spoke, or went silent, must not look like a pass.

Driven through ``sae m0`` with made-up logs and a stand-in parser whose "save" file holds only its in-game date.
The ``[HH:MM:SS]`` game.log stamp is UNVERIFIED.
"""

from __future__ import annotations

import json
import os
import shlex
import sys
import zipfile
from datetime import datetime
from pathlib import Path

import pytest

from sae.cli import main as sae_main
from sae.m0 import results

ROOT = Path(__file__).resolve().parents[3]
DOC = json.loads((ROOT / "parser" / "fixtures" / "turtle_small" / "expected.json").read_text(encoding="utf-8"))

NOISE = "[20:00:00][game.cpp:1]: Game started\n[20:00:01][x.cpp:2]: some vanilla line\n"
HELLO = "[20:00:02][effect.cpp:9]: SAE|v1|HELLO|2200.01.01|mod=0.1.0|schema=1|period=1|quiet=0|mp=0\n"


def _hb(month: int) -> str:
    return f"[20:0{month}:00][effect.cpp:9]: SAE|v1|HB|2200.{month + 1:02}.01|m={month}|period=1|quiet=0\n"


HEALTHY = NOISE + HELLO + _hb(1) + _hb(2) + _hb(3)  # last heartbeat 2200.04.01
ON = "MOD: ON"
OFF = "MOD: OFF, because the mod never spoke (no SAE line in game.log)"


def _at(day: int, hour: int, minute: int = 0) -> float:
    return datetime(2026, 12, day, hour, minute).timestamp()  # local time, as the game writes its stamps


def _file(path: Path, text: str, mtime: float) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    os.utime(path, (mtime, mtime))
    return path


def _parser(tmp_path: Path) -> Path:
    """Stand-in ``sae-parse``: the save's text is its in-game date. A save holding ``broken`` fails to parse."""
    script = tmp_path / "fake_parse.py"
    script.write_text(
        "import json, sys\n"
        f"doc = {DOC!r}\n"
        "a = sys.argv[1:]\n"
        "assert a[0] == 'parse' and a[a.index('--sections') + 1] == 'meta'\n"
        "date = open(a[a.index('--save') + 1], encoding='utf-8').read().strip()\n"
        "if date == 'broken':\n    sys.exit(4)\n"
        "doc['parser_version'] = '0.1.0'\n"
        "doc['save'] = {'path': 'x.sav', 'size_bytes': 1, 'mtime_ns': 1}\n"
        "doc['cost'] = {'rss_peak_bytes': 1, 'cpu_s': 0.1, 'wall_s': 0.1}\n"
        "doc['meta'] = {'game_version': 'v', 'date': date, 'ironman': False}\n"
        "sys.stdout.write(json.dumps(doc))\n",
        encoding="utf-8",
    )
    if sys.platform == "win32":
        exe = tmp_path / "fake-sae-parse.cmd"
        exe.write_text(f'@"{sys.executable}" "{script}" %*\n', encoding="utf-8")
    else:
        exe = tmp_path / "fake-sae-parse"
        exe.write_text(f'#!/bin/sh\nexec {shlex.quote(sys.executable)} {shlex.quote(str(script))} "$@"\n')
        exe.chmod(0o755)
    return exe


class Session:
    """A fake Stellaris folder: game.log last written 2026-12-10 21:00, its first stamp 20:00."""

    def __init__(self, tmp_path: Path) -> None:
        self.tmp = tmp_path
        self.user = tmp_path / "Stellaris"
        self.res = tmp_path / "res"
        self.exe = _parser(tmp_path)
        _file(self.user / "logs" / "error.log", "[20:00:00] some vanilla error\n", _at(10, 21))

    def log(self, text: str, mtime: float | None = None) -> None:
        _file(self.user / "logs" / "game.log", text, mtime or _at(10, 21))

    def error(self, text: str) -> None:
        _file(self.user / "logs" / "error.log", text, _at(10, 21))

    def save(self, date: str, mtime: float | None = None, name: str = "empire/autosave.sav") -> Path:
        return _file(self.user / "save games" / name, date, mtime or _at(10, 20, 30))

    def m0(self, *args: str, exe: Path | None = None) -> int:
        return sae_main(["m0", "--user-dir", str(self.user), "--results", str(self.res),
                         "--parser-exe", str(exe or self.exe), *args])


@pytest.fixture()
def s(tmp_path: Path) -> Session:
    return Session(tmp_path)


def _checks(s: Session, capsys: pytest.CaptureFixture[str], *m03: str) -> tuple[str, str]:
    """Run both checks; return their outputs."""
    assert s.m0("check", "M0-2") == 0
    first = capsys.readouterr().out
    assert s.m0("check", "M0-3", *m03) == 0
    return first, capsys.readouterr().out


def _last(out: str) -> str:
    return out.rstrip("\n").splitlines()[-1]


def _status(s: Session, check: str) -> str:
    return results.status_of(results.load(s.res, check))


def _summary(s: Session, capsys: pytest.CaptureFixture[str]) -> str:
    assert s.m0("summary") == 0
    capsys.readouterr()
    return (s.res / "m0_results.md").read_text(encoding="utf-8")


# --- one ON/OFF line --------------------------------------------------------------------------------------------


def test_mod_off_is_inconclusive_and_off(s: Session, capsys: pytest.CaptureFixture[str]) -> None:
    s.log(NOISE)
    two, three = _checks(s, capsys)
    assert _status(s, "M0-2") == "inconclusive" and "never spoke" in two
    assert _last(two) == _last(three) == OFF
    assert OFF in _summary(s, capsys)


def test_healthy_logs_are_on(s: Session, capsys: pytest.CaptureFixture[str]) -> None:
    s.log(HEALTHY)
    s.save("2200.04.01")
    two, three = _checks(s, capsys)
    assert _status(s, "M0-2") == _status(s, "M0-3") == "pass"
    assert _last(two) == _last(three) == ON
    assert f"\n{ON}\n" in _summary(s, capsys)


def test_summary_before_both_checks(s: Session, capsys: pytest.CaptureFixture[str]) -> None:
    s.log(HEALTHY)
    assert s.m0("check", "M0-2") == 0
    capsys.readouterr()
    assert "MOD: not checked yet" in _summary(s, capsys)


def test_errors_and_speaking(s: Session, capsys: pytest.CaptureFixture[str]) -> None:
    s.log(HEALTHY)
    s.save("2200.04.01")
    s.error("[20:00:00] Error in common/ai_budget/sae_budgets.txt\n")
    two, three = _checks(s, capsys)
    assert _status(s, "M0-2") == "fail"
    assert _last(two) == _last(three) == "MOD: ON, with problems: 1 error.log line(s) mention sae"


def test_malformed_lines_count_as_speaking(s: Session, capsys: pytest.CaptureFixture[str]) -> None:
    s.log(NOISE + "SAE|v1|HB|broken\n")
    two, _ = _checks(s, capsys)
    assert _status(s, "M0-2") == "pass"
    assert _last(two).startswith("MOD: ON, with problems: no HELLO; no heartbeat; 1 malformed line(s)")


@pytest.mark.parametrize("name", ["game.log", "error.log"])
def test_missing_log_is_unknown(s: Session, capsys: pytest.CaptureFixture[str], name: str) -> None:
    s.log(HEALTHY)
    (s.user / "logs" / name).unlink()
    two, three = _checks(s, capsys)
    assert _status(s, "M0-2") == "inconclusive"
    assert _last(two) == _last(three) == f"MOD: UNKNOWN, because {name} was not found"


def test_a_recorded_fail_is_never_plain_on(s: Session, capsys: pytest.CaptureFixture[str]) -> None:
    s.log(HEALTHY)
    s.save("2200.04.01")
    _checks(s, capsys)
    assert s.m0("record", "M0-3", "fail") == 0
    capsys.readouterr()
    assert "MOD: ON, with problems: M0-3 recorded as fail" in _summary(s, capsys)


# --- plugins ----------------------------------------------------------------------------------------------------

INIT = ("init", "--game-version", "4.6", "--checksum", "abcd")


def test_error_filter_on_makes_a_pass_inconclusive(s: Session, capsys: pytest.CaptureFixture[str]) -> None:
    s.log(HEALTHY)
    s.save("2200.04.01")
    assert s.m0(*INIT, "--plugins", "Performance Accelerator", "--error-filter", "on") == 0
    two, three = _checks(s, capsys)
    assert _status(s, "M0-2") == "inconclusive" and "drops repeated error.log lines" in two
    assert _last(two) == _last(three) == "MOD: ON, with problems: M0-2 proves nothing while the error filter is on"
    text = _summary(s, capsys)
    assert "- plugins: Performance Accelerator" in text and "- error_filter: on" in text


def test_error_filter_on_keeps_a_fail(s: Session, capsys: pytest.CaptureFixture[str]) -> None:
    s.log(HEALTHY)
    s.error("sae.0 failed\n")
    assert s.m0(*INIT, "--plugins", "x 1", "--error-filter", "on") == 0
    assert s.m0("check", "M0-2") == 0
    assert _status(s, "M0-2") == "fail"


def test_plugin_without_filter_answer_is_refused(s: Session, capsys: pytest.CaptureFixture[str]) -> None:
    assert s.m0(*INIT, "--plugins", "Stellaris Multithreading 1.0.1") == 2
    err = capsys.readouterr().err
    assert "--error-filter" in err and "error_log_dedup" in err and "scope_switch_err_dedup" in err
    assert not (s.res / "env.json").exists()
    assert s.m0(*INIT, "--plugins", "none") == 0
    assert s.m0(*INIT) == 0
    assert s.m0(*INIT, "--plugins", "x", "--error-filter", "off") == 0


def test_old_env_json_still_works(s: Session, capsys: pytest.CaptureFixture[str]) -> None:
    s.res.mkdir()
    (s.res / "env.json").write_text(json.dumps({"game_version": "4.4", "checksum": "c", "playset": "sae"}))
    s.log(HEALTHY)
    s.save("2200.04.01")
    two, _ = _checks(s, capsys)
    assert _status(s, "M0-2") == "pass" and _last(two) == ON
    assert "- plugins: (not recorded" in _summary(s, capsys)


def test_pack_scrubs_typed_plugins_text(s: Session, capsys: pytest.CaptureFixture[str], tmp_path: Path) -> None:
    typed = r"my build at C:\Users\WinJane\mt.dll"
    assert s.m0(*INIT, "--plugins", typed, "--error-filter", "off") == 0
    assert s.m0("summary") == 0
    out = tmp_path / "o.zip"
    assert s.m0("pack", "--out", str(out)) == 0
    zf = zipfile.ZipFile(out)
    assert {"env.json", "m0_results.md"} <= set(zf.namelist())
    for name in zf.namelist():
        text = zf.read(name).decode()
        assert "winjane" not in text.lower() and "my build at ~" in text, (name, text)
    assert "--plugins" in capsys.readouterr().out  # the privacy notice names it


# --- silence ----------------------------------------------------------------------------------------------------


def test_log_cut_early_then_later_save_fails(s: Session, capsys: pytest.CaptureFixture[str]) -> None:
    s.log(HEALTHY)
    s.save("2200.06.01")
    two, three = _checks(s, capsys)
    why = "the mod went silent: last heartbeat 2200.04.01, save is at 2200.06.01"
    assert _status(s, "M0-3") == "fail" and why in three
    assert _last(two) == _last(three) == f"MOD: ON, with problems: {why}"
    assert why in _summary(s, capsys)


@pytest.mark.parametrize("date", ["2200.05.01", "2200.04.15", "2200.01.01"])
def test_one_month_ahead_or_behind_is_not_silence(s: Session, capsys: pytest.CaptureFixture[str], date: str) -> None:
    s.log(HEALTHY)
    s.save(date)
    _, three = _checks(s, capsys)
    assert _status(s, "M0-3") == "pass" and _last(three) == ON


def test_newest_save_is_the_one_read_and_save_overrides(s: Session, capsys: pytest.CaptureFixture[str]) -> None:
    s.log(HEALTHY)
    old = s.save("2300.01.01", _at(10, 20, 10), "other/old.sav")
    s.save("2200.04.01", _at(10, 20, 40))
    _, three = _checks(s, capsys)
    assert _last(three) == ON
    assert s.m0("check", "M0-3", "--save", str(old)) == 0
    assert "the mod went silent" in _last(capsys.readouterr().out)


@pytest.mark.parametrize(
    ("log", "save", "saved_at", "reason"),
    [
        (HEALTHY, "2300.01.01", _at(10, 19, 59), "the newest save is older than this game session"),
        (HEALTHY.replace("[20:", "[??:"), "2300.01.01", None, "no time stamp in game.log"),
        (HEALTHY, "broken", None, "sae-parse could not read the save"),
        (HEALTHY, None, None, "no save found"),
    ],
    ids=["other-campaign", "no-stamp", "parse-fails", "no-save"],
)
def test_silence_not_checked(
    s: Session, capsys: pytest.CaptureFixture[str], log: str, save: str | None, saved_at: float | None, reason: str,
) -> None:
    s.log(log)
    if save is not None:
        s.save(save, saved_at)
    two, three = _checks(s, capsys)
    assert _status(s, "M0-3") == "pass" and f"silence not checked: {reason}" in three
    assert _last(two) == _last(three) == f"{ON} (silence check not done: {reason})"
    assert f"silence check not done: {reason}" in _summary(s, capsys)


def test_missing_parser_does_not_fail(s: Session, capsys: pytest.CaptureFixture[str], tmp_path: Path) -> None:
    s.log(HEALTHY)
    s.save("2300.01.01")
    assert s.m0("check", "M0-2", exe=tmp_path / "nope") == 0
    assert s.m0("check", "M0-3", exe=tmp_path / "nope") == 0
    assert _status(s, "M0-3") == "pass"
    assert _last(capsys.readouterr().out) == f"{ON} (silence check not done: sae-parse not found)"


@pytest.mark.parametrize(("saved_at", "silent"), [(_at(9, 23, 55), True), (_at(9, 23, 40), False)])
def test_session_over_midnight(
    s: Session, capsys: pytest.CaptureFixture[str], saved_at: float, silent: bool,
) -> None:
    """Stamp 23:50, game.log last written 00:30 the next day: the session began on the earlier day."""
    s.log(NOISE.replace("20:00:00", "23:50:00") + HELLO + _hb(1) + _hb(2) + _hb(3), _at(10, 0, 30))
    s.save("2200.09.01", saved_at)
    _, three = _checks(s, capsys)
    assert _status(s, "M0-3") == ("fail" if silent else "pass")
    assert ("went silent" in _last(three)) is silent


# --- summary shows the newest answer ----------------------------------------------------------------------------


def _both_pass(s: Session, capsys: pytest.CaptureFixture[str]) -> None:
    s.log(HEALTHY)
    s.save("2200.04.01")
    assert _last(_checks(s, capsys)[1]) == ON


def _mod_of_summary(s: Session, capsys: pytest.CaptureFixture[str]) -> str:
    return next(line for line in _summary(s, capsys).splitlines() if line.startswith("MOD:"))


@pytest.mark.parametrize("rerun", ["M0-2", "M0-3"])
@pytest.mark.parametrize("tie", [False, True], ids=["newer", "same-second"])
def test_summary_shows_problems_found_by_one_rerun(
    s: Session, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch, rerun: str, tie: bool,
) -> None:
    """Errors appear and only M0-3 is rerun; the mod goes silent and only M0-2 is rerun."""
    now = ["2026-12-10T21:00:00+00:00"]
    monkeypatch.setattr(results, "_now", lambda: now[0])
    _both_pass(s, capsys)
    if not tie:
        now[0] = "2026-12-10T21:05:00+00:00"
    if rerun == "M0-3":
        s.error("sae.0 failed\n")
        expected = "MOD: ON, with problems: 1 error.log line(s) mention sae"
    else:
        s.save("2200.09.01", _at(10, 20, 45))
        expected = "MOD: ON, with problems: the mod went silent: last heartbeat 2200.04.01, save is at 2200.09.01"
    assert s.m0("check", rerun) == 0
    capsys.readouterr()
    assert _mod_of_summary(s, capsys) == expected


def test_summary_applies_a_filter_recorded_after_the_checks(s: Session, capsys: pytest.CaptureFixture[str]) -> None:
    _both_pass(s, capsys)
    assert s.m0(*INIT, "--plugins", "x", "--error-filter", "on") == 0
    assert _mod_of_summary(s, capsys) == "MOD: ON, with problems: M0-2 proves nothing while the error filter is on"


def test_summary_of_an_older_kits_results(s: Session, capsys: pytest.CaptureFixture[str]) -> None:
    for check in ("M0-2", "M0-3"):
        results.save_auto(s.res, check, "pass", {}, [])
    assert _mod_of_summary(s, capsys) == "MOD: not checked yet"


# --- reloads, locked logs, typed input --------------------------------------------------------------------------


def _hbs(*dates: str) -> str:
    return "".join(f"[20:05:00][effect.cpp:9]: SAE|v1|HB|{d}|m={i}|period=1|quiet=0\n" for i, d in enumerate(dates, 1))


@pytest.mark.parametrize(
    ("beats", "save"),
    [
        (_hbs("2200.05.01", "2200.06.01", "2200.07.01") + HELLO + _hbs("2200.04.01"), "2200.07.02"),
        (_hbs("2230.02.01", "2230.03.01") + HELLO + _hbs("2200.02.01", "2200.03.01"), "2230.03.01"),
    ],
    ids=["reloaded-older-save", "second-campaign"],
)
def test_a_reload_or_second_campaign_is_not_silence(
    s: Session, capsys: pytest.CaptureFixture[str], beats: str, save: str,
) -> None:
    s.log(NOISE + HELLO + beats)
    s.save(save)
    _, three = _checks(s, capsys)
    why = "a save was reloaded or another campaign was played"
    assert _status(s, "M0-3") == "pass" and _last(three) == f"{ON} (silence check not done: {why})"


def test_silence_after_a_reload_still_fails(s: Session, capsys: pytest.CaptureFixture[str]) -> None:
    s.log(NOISE + HELLO + _hbs("2200.02.01", "2200.03.01") + HELLO + _hbs("2200.03.01"))
    s.save("2200.09.01")
    _, three = _checks(s, capsys)
    assert _status(s, "M0-3") == "fail" and "went silent" in _last(three)


@pytest.mark.parametrize("name", ["game.log", "error.log"])
def test_unreadable_log_is_unknown(
    s: Session, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch, name: str,
) -> None:
    s.log(HEALTHY)
    real = Path.open

    def locked(path: Path, *args: object, **kwargs: object) -> object:
        if path.name == name:
            raise PermissionError(13, "Permission denied", str(path))
        return real(path, *args, **kwargs)  # type: ignore[call-overload]

    monkeypatch.setattr(Path, "open", locked)
    two, three = _checks(s, capsys)
    assert _last(two) == _last(three) == f"MOD: UNKNOWN, because {name} could not be read"
    assert "Errno" not in two + three and "Permission denied" not in two + three
    assert _status(s, "M0-2") == "inconclusive"


@pytest.mark.parametrize("none", ["no", "N/A", "-", " None "])
def test_words_for_no_plugin(s: Session, none: str) -> None:
    assert s.m0(*INIT, "--plugins", none) == 0


@pytest.mark.parametrize("check", ["M0-2", "M0-3"])
def test_a_save_that_does_not_exist_is_refused(
    s: Session, capsys: pytest.CaptureFixture[str], check: str,
) -> None:
    s.log(HEALTHY)
    assert s.m0("check", check, "--save", str(s.tmp / "nope.sav")) == 2
    assert "file not found" in capsys.readouterr().err
    assert results.load(s.res, check) is None


def test_steps_two_and_three_of_m0_2_are_the_copies(s: Session, capsys: pytest.CaptureFixture[str]) -> None:
    """The first game session guide points at them by number."""
    assert s.m0("steps", "M0-2") == 0
    steps = {line.split(".")[0].strip(): line for line in capsys.readouterr().out.splitlines() if ". " in line}
    assert "robocopy" in steps["2"] and "sae_bridge.mod" in steps["3"] and "Copy" in steps["3"]

"""Read-only evidence analyzers for the automatic M0 checks.

Every function here only reads files the maintainer produced (game.log, error.log, a save, a Workshop
folder) and runs ``sae-parse`` on a save. Nothing is written to the game's folders. The behaviours these
analyzers look for are UNVERIFIED (A-02..A-42) until a real game produces the evidence.
"""

from __future__ import annotations

import json
import re
import subprocess
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Literal

from pydantic import ValidationError

from sae.contracts.c1_log import (
    PREFIX,
    AckRecord,
    HeartbeatRecord,
    HelloRecord,
    LogLineError,
    LogRecord,
    PlayerRecord,
    SnapRecord,
    parse_log_line,
)
from sae.contracts.c4_parse import PARSE_OUTPUT_ADAPTER, ParseResult

Status = Literal["pass", "fail", "inconclusive"]

HOOK = "str_var_ai_ship_data_factor_"
PARSE_BUDGET_S = 3.0
_PADDED_DATE = re.compile(r"^\d+\.\d{2}\.\d{2}$")
_SAMPLE = 5
#: "sae" as a word or name prefix (sae_bridge, sae.0, sae_effects.txt), not inside other words.
_SAE_WORD = re.compile(r"\bsae(?![a-z])", re.IGNORECASE)
#: UNVERIFIED: game.log lines start with the local wall time as ``[HH:MM:SS]``.
_STAMP = re.compile(r"^\ufeff?\[([01]\d|2[0-3]):([0-5]\d):([0-5]\d)\]")
#: A save this many game months past the last heartbeat means the mod went silent. One month apart is fine
#: (which of the autosave and the heartbeat comes first at a month boundary is UNVERIFIED).
SILENT_MONTHS = 2
META_TIMEOUT_S = 30.0


@dataclass(frozen=True)
class Verdict:
    """Outcome of one automatic check: status, evidence for the results file, human-readable notes."""

    status: Status
    evidence: dict[str, object] = field(default_factory=dict)
    notes: tuple[str, ...] = ()


@dataclass(frozen=True)
class LogScan:
    """Every ``SAE|`` line of a game.log, parsed with the C1 parser."""

    records: tuple[LogRecord, ...]
    raw_dates: tuple[str, ...]
    prefixes: tuple[str, ...]
    bad_lines: tuple[str, ...]
    decode_errors: int


def scan_game_log(path: Path) -> LogScan:
    """Parse every ``SAE|`` line in ``path`` (A-04 prefix, A-05 date token and A-16 UTF-8 are recorded).

    Streams the file line by line. A final line without a newline is skipped: the game may still be writing it.
    """
    records: list[LogRecord] = []
    raw_dates: list[str] = []
    prefixes: list[str] = []
    bad: list[str] = []
    decode_errors = 0
    with path.open("rb") as fh:
        for raw in fh:
            if not raw.endswith(b"\n"):
                break
            try:
                line = raw.decode("utf-8")
            except UnicodeDecodeError:
                decode_errors += 1
                line = raw.decode("utf-8", errors="replace")
            start = line.find(PREFIX)
            if start < 0:
                continue
            prefixes.append(line[:start])
            try:
                record = parse_log_line(line)
            except LogLineError as exc:
                bad.append(f"{exc.code}: {line[:200].rstrip()}")
                continue
            if record is not None:
                records.append(record)
                raw_dates.append(line[start:].split("|", 4)[3])
    return LogScan(tuple(records), tuple(raw_dates), tuple(prefixes), tuple(bad), decode_errors)


def duplicate_heartbeats(records: tuple[LogRecord, ...]) -> list[str]:
    """HB dates printed twice within one session (A-40).

    A HELLO or a heartbeat date that does not move forward (a reload of an earlier save) starts a new session,
    so months replayed after a reload are not duplicates.
    """
    dups: list[str] = []
    last: tuple[str, int] | None = None
    for r in records:
        if isinstance(r, HelloRecord):
            last = None
        elif isinstance(r, HeartbeatRecord):
            date = str(r.date)
            # same date with m not moving forward = a reload of a save taken that day: new session
            if last is not None and date == last[0] and r.m > last[1]:
                dups.append(date)
            last = (date, r.m)
    return dups


def skipped_months(records: tuple[LogRecord, ...]) -> list[str]:
    """HB dates whose mod counter ``m`` jumped by more than 1 within a session (a month without HB, A-40)."""
    gaps: list[str] = []
    last_m: int | None = None
    for r in records:
        if isinstance(r, HelloRecord):
            last_m = None
        elif isinstance(r, HeartbeatRecord):
            if last_m is not None and r.m > last_m + 1:
                gaps.append(str(r.date))
            last_m = r.m
    return gaps


def _of(scan: LogScan, kind: type[LogRecord]) -> list[LogRecord]:
    return [r for r in scan.records if isinstance(r, kind)]


def check_starnet(starnet_dir: Path) -> Verdict:
    """M0-1: grep a StarNet Workshop folder for the ship-size hook (A-22)."""
    if not starnet_dir.is_dir():
        return Verdict("inconclusive", notes=(f"not a folder: {starnet_dir}",))
    hits = sorted(
        str(p.relative_to(starnet_dir))
        for p in starnet_dir.rglob("*.txt")
        if HOOK in p.read_text(encoding="utf-8", errors="replace")
    )
    version = None
    descriptor = starnet_dir / "descriptor.mod"
    if descriptor.is_file():
        found = re.search(r'supported_version\s*=\s*"([^"]+)"', descriptor.read_text(errors="replace"))
        version = found.group(1) if found else None
    evidence: dict[str, object] = {"files_with_hook": hits[:20], "hook_files": len(hits), "supported_version": version}
    return Verdict("pass" if hits else "fail", evidence, (f"{len(hits)} file(s) contain {HOOK}",))


def check_error_log(error_log: Path, game_log: Path | None = None, *, error_filter: str = "") -> Verdict:
    """M0-2: zero ``error.log`` lines mentioning sae (A-01), from a mod that spoke in ``game.log``.

    A switched-off mod logs no errors either, and a plugin's error filter (``error_filter="on"``) can hide them,
    so neither case is a pass.
    """
    game_log = game_log or error_log.parent / "game.log"
    mod_log = "missing"
    if game_log.is_file():
        try:
            mod_log = "speaks" if scan_game_log(game_log).prefixes else "silent"
        except OSError:
            mod_log = "unreadable"
    evidence: dict[str, object] = {"mod_log": mod_log, "error_filter": error_filter}
    if not error_log.is_file():
        evidence["missing"] = "error.log"
        return Verdict("inconclusive", evidence, (f"missing: {error_log} (launch the game once first)",))
    try:
        text = error_log.read_text(encoding="utf-8", errors="replace")
    except OSError:
        evidence["unreadable"] = "error.log"
        return Verdict("inconclusive", evidence, ("could not read error.log",))
    lines = [ln for ln in text.splitlines() if _SAE_WORD.search(ln)]
    evidence.update({"sae_error_lines": len(lines), "sample": lines[:_SAMPLE]})
    notes = [f"{len(lines)} error.log line(s) mention sae"]
    status: Status = "fail" if lines else "pass"
    if not lines and mod_log != "speaks":
        why = {"missing": "is missing", "silent": "has no SAE line", "unreadable": "could not be read"}[mod_log]
        notes.append(f"game.log {why}, so zero errors proves nothing" + (": the mod never spoke"
                     if mod_log != "unreadable" else ""))
        status = "inconclusive"
    elif not lines and error_filter == "on":
        notes.append("the error filter is on (a plugin drops repeated error.log lines), so zero errors proves nothing")
        status = "inconclusive"
    return Verdict(status, evidence, tuple(notes))


def session_start(game_log: Path) -> float | None:
    """When this game session began (epoch seconds), or None if game.log has no time stamp.

    The first stamp is put on the day game.log was last written, or the day before if that would be later
    (the session ran over midnight). Local time, like the stamp (UNVERIFIED).

    Limit: across the autumn clock change the stamped hour happens twice, so the estimate can be an hour off.
    """
    with game_log.open(encoding="utf-8", errors="replace") as fh:
        found = next((m for line in fh if (m := _STAMP.match(line))), None)
    if found is None:
        return None
    end = datetime.fromtimestamp(game_log.stat().st_mtime).astimezone().replace(tzinfo=None)
    hour, minute, second = (int(g) for g in found.groups())
    start = end.replace(hour=hour, minute=minute, second=second, microsecond=0)
    if start > end:
        start -= timedelta(days=1)
    return start.timestamp()


def _months(date: str) -> int:
    year, month = date.split(".")[:2]
    return int(year) * 12 + int(month)


def _save_date(parser_exe: Path, save: Path) -> str | None:
    """The in-game date in ``save``'s meta entry (``--sections meta``, read-only), or None if unreadable."""
    try:
        code, out, _err, _wall = run_exe(parser_exe, ["parse", "--save", str(save), "--sections", "meta"],
                                         META_TIMEOUT_S)
        doc = PARSE_OUTPUT_ADAPTER.validate_python(json.loads(out))
    except (OSError, subprocess.TimeoutExpired, ValueError):  # ValueError covers JSON, UTF-8 and validation
        return None
    return str(doc.meta.date) if code == 0 and isinstance(doc, ParseResult) else None


def _ymd(date: str) -> tuple[int, ...]:
    return tuple(int(part) for part in date.split("."))


def check_silence(
    game_log: Path, beats: list[str], parser_exe: Path | None, save_dir: Path | None, save: Path | None,
) -> tuple[str | None, str | None]:
    """Compare the last heartbeat with the newest save: ``(went-silent message, why-not-checked)``.

    ``beats`` holds every heartbeat date in the log, in order. Only a save written during this game session is
    judged. If the save is well past the last heartbeat but an earlier one matches it, an older save was
    reloaded or a second campaign played, so nothing is judged.
    """
    if not beats:
        return None, "no heartbeat in game.log"
    if parser_exe is None or not parser_exe.is_file():
        return None, "sae-parse not found"
    try:
        newest = save is None
        if save is None and save_dir is not None:
            save = max((f for f in save_dir.rglob("*.sav") if f.is_file()), key=lambda f: f.stat().st_mtime,
                       default=None)
        if save is None or not save.is_file():
            return None, "no save found"
        start = session_start(game_log)
        if start is None:
            return None, "no time stamp in game.log"
        if save.stat().st_mtime < start:
            return None, f"the {'newest ' if newest else ''}save is older than this game session"
    except OSError:
        return None, "the save could not be read"
    date = _save_date(parser_exe, save)
    if date is None:
        return None, "sae-parse could not read the save"
    last_hb = beats[-1]
    if _months(date) - _months(last_hb) < SILENT_MONTHS:
        return None, None
    matching = max((d for d in beats if _ymd(d) <= _ymd(date)), key=_ymd, default=None)
    if matching is not None and _months(date) - _months(matching) < SILENT_MONTHS:
        return None, "a save was reloaded or another campaign was played"
    return f"the mod went silent: last heartbeat {last_hb}, save is at {date}", None


def check_log_channel(
    game_log: Path, *, parser_exe: Path | None = None, save_dir: Path | None = None, save: Path | None = None,
) -> Verdict:
    """M0-3: HELLO and HB lines reach game.log, one HB per month, names resolved (A-02..A-42).

    Also fails when the newest save of this session is well past the last heartbeat (the mod went silent).
    """
    if not game_log.is_file():
        return Verdict("inconclusive", {"missing": "game.log"}, (f"missing: {game_log}",))
    try:
        scan = scan_game_log(game_log)
    except OSError:
        return Verdict("inconclusive", {"unreadable": "game.log"}, ("could not read game.log",))
    hbs = [r for r in scan.records if isinstance(r, HeartbeatRecord)]
    dups = duplicate_heartbeats(scan.records)
    skipped = skipped_months(scan.records)
    # C1: a redacted PLYR stub carries no name (C6 §3), so only named records count here.
    names = [r.name for r in scan.records if isinstance(r, SnapRecord | PlayerRecord) and r.name is not None]
    hellos = _of(scan, HelloRecord)
    unresolved = sum(1 for n in names if "[" in n)
    silent, unchecked = check_silence(game_log, [str(r.date) for r in hbs], parser_exe, save_dir, save)
    problems = [text for bad, text in (
        (silent, silent),
        (not hellos, "no HELLO"),
        (not hbs, "no heartbeat"),
        (dups, "a month has two heartbeats"),
        (skipped, "a month has no heartbeat"),
        (scan.bad_lines, f"{len(scan.bad_lines)} malformed line(s)"),
        (unresolved, "unresolved names"),
    ) if bad and text]
    evidence: dict[str, object] = {
        "speaks": bool(scan.prefixes),
        "problems": problems,
        "silence_unchecked": unchecked,
        "sae_lines": len(scan.records),
        "hello": len(hellos),
        "hb": len(hbs),
        "duplicate_hb_dates": dups[:_SAMPLE],
        "skipped_hb_months": skipped[:_SAMPLE],
        "bad_lines": list(scan.bad_lines[:_SAMPLE]),
        "prefix_sample": sorted(set(scan.prefixes))[:3],
        "raw_date_sample": list(scan.raw_dates[:3]),
        "dates_zero_padded": all(_PADDED_DATE.match(d) for d in scan.raw_dates) if scan.raw_dates else None,
        "unresolved_names": unresolved,
        "fallback_names": sum(1 for n in names if n == "?"),
        "utf8_decode_errors": scan.decode_errors,
        "mp_values": sorted({r.mp for r in hellos if isinstance(r, HelloRecord) and r.mp is not None}),
    }
    notes = [f"{len(hellos)} HELLO, {len(hbs)} HB, {len(scan.bad_lines)} malformed SAE line(s)"]
    if silent:
        notes.append(silent)
    if unchecked:
        notes.append(f"silence not checked: {unchecked}")
    return Verdict("fail" if problems else "pass", evidence, tuple(notes))


FILTER_PROBLEM = "M0-2 proves nothing while the error filter is on"


@dataclass(frozen=True)
class ModState:
    """The one ON/OFF answer. ``fixed`` holds an OFF or UNKNOWN line; otherwise the mod is ON."""

    fixed: str | None = None
    problems: tuple[str, ...] = ()
    unchecked: str | None = None

    def line(self, extra: tuple[str, ...] = ()) -> str:
        """The printed line, with ``extra`` problems added to an ON answer."""
        if self.fixed:
            return self.fixed
        problems = list(dict.fromkeys((*self.problems, *extra)))
        line = f"MOD: ON, with problems: {'; '.join(problems)}" if problems else "MOD: ON"
        return f"{line} (silence check not done: {self.unchecked})" if self.unchecked else line


def mod_state(m02: Verdict, m03: Verdict) -> ModState:
    """Judge the mod from the M0-2 and M0-3 verdicts. Plain ``MOD: ON`` needs both to be a pass."""
    if m03.evidence.get("missing"):
        return ModState("MOD: UNKNOWN, because game.log was not found")
    if m03.evidence.get("unreadable"):
        return ModState("MOD: UNKNOWN, because game.log could not be read")
    if m03.evidence.get("speaks") is False:
        return ModState("MOD: OFF, because the mod never spoke (no SAE line in game.log)")
    if m02.evidence.get("missing"):
        return ModState("MOD: UNKNOWN, because error.log was not found")
    if m02.evidence.get("unreadable"):
        return ModState("MOD: UNKNOWN, because error.log could not be read")
    problems: list[str] = []
    if errors := m02.evidence.get("sae_error_lines"):
        problems.append(f"{errors} error.log line(s) mention sae")
    elif m02.status != "pass":
        problems.append(FILTER_PROBLEM if m02.evidence.get("error_filter") == "on" else f"M0-2 is {m02.status}")
    if m03.status != "pass":
        found = m03.evidence.get("problems")
        problems += found if isinstance(found, list) and found else [f"M0-3 is {m03.status}"]
    unchecked = m03.evidence.get("silence_unchecked")
    return ModState(None, tuple(problems), str(unchecked) if unchecked else None)


def check_snapshots(game_log: Path) -> Verdict:
    """M0-5: SNAP lines carry numeric stats and sids (A-06, A-31, A-38); prints values for M0-6 staging."""
    if not game_log.is_file():
        return Verdict("inconclusive", notes=(f"missing: {game_log}",))
    scan = scan_game_log(game_log)
    snaps = [r for r in scan.records if isinstance(r, SnapRecord)]
    players = [r for r in scan.records if isinstance(r, PlayerRecord)]
    hbs = [r for r in scan.records if isinstance(r, HeartbeatRecord)]
    with_fleet = [s for s in snaps if s.fleet is not None]
    evidence: dict[str, object] = {
        "snap": len(snaps),
        "snap_with_fleet": len(with_fleet),
        "managed_sids": sorted({s.sid for s in snaps})[:20],
        "player_sid": players[-1].sid if players else None,
        "latest_m": hbs[-1].m if hbs else None,
        "sample": [f"sid={s.sid} fleet={s.fleet} name={s.name}" for s in with_fleet[-3:]],
    }
    notes = (
        f"{len(snaps)} SNAP ({len(with_fleet)} with fleet power); player sid {evidence['player_sid']}; "
        f"latest HB m={evidence['latest_m']}",
    )
    return Verdict("pass" if with_fleet else "fail", evidence, notes)


def check_ack(game_log: Path, sid: int, seq: int) -> Verdict:
    """M0-6: an ACK for the staged (sid, seq) says APPLIED/OK (A-08..A-12)."""
    if not game_log.is_file():
        return Verdict("inconclusive", notes=(f"missing: {game_log}",))
    acks = [r for r in scan_game_log(game_log).records if isinstance(r, AckRecord) and r.sid == sid and r.seq == seq]
    if not acks:
        return Verdict("fail", {"sid": sid, "seq": seq, "acks": []}, (f"no ACK for sid={sid} seq={seq} yet",))
    last = acks[-1]
    evidence: dict[str, object] = {
        "sid": sid, "seq": seq, "acks": [f"{a.status.value}/{a.code.value} on {a.date}" for a in acks],
    }
    applied = last.status.value == "APPLIED" and last.code.value == "OK"
    return Verdict("pass" if applied else "fail", evidence, (f"ACK {last.status.value}/{last.code.value}",))


def run_exe(exe: Path, args: list[str], timeout_s: float = 60.0) -> tuple[int, str, str, float]:
    """Run ``exe args`` once (the kit's only process launch); return exit code, stdout, stderr and wall seconds."""
    start = time.perf_counter()
    proc = subprocess.run(  # fixed argv, no shell
        [str(exe), *args], capture_output=True, text=True, timeout=timeout_s, check=False,
    )
    return proc.returncode, proc.stdout, proc.stderr, time.perf_counter() - start


def run_parser(parser_exe: Path, save: Path, timeout_s: float = 60.0) -> tuple[int, str, float]:
    """Run ``sae-parse parse --save`` once (read-only on the save); return exit code, stdout and wall seconds."""
    code, out, _err, wall = run_exe(parser_exe, ["parse", "--save", str(save)], timeout_s)
    return code, out, wall


def check_parse(parser_exe: Path | None, save: Path, *, want_ironman: bool = False) -> Verdict:
    """M0-11 / M0-14: time one parse, validate it as C4 output, show fields to compare with the UI."""
    if parser_exe is None or not parser_exe.is_file():
        return Verdict("inconclusive", notes=("sae-parse not found: build it (cargo build --release -j 1)",))
    if not save.is_file():
        return Verdict("inconclusive", notes=(f"missing save: {save}",))
    try:
        _, _, cold = run_parser(parser_exe, save)  # first run warms the disk cache; the second is judged
        code, out, wall = run_parser(parser_exe, save)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return Verdict("fail", {"error": str(exc)[:300]}, (f"sae-parse did not finish: {exc}"[:300],))
    try:
        doc = PARSE_OUTPUT_ADAPTER.validate_python(json.loads(out))
    except (json.JSONDecodeError, ValidationError) as exc:
        return Verdict("fail", {"exit_code": code, "wall_s": round(wall, 3)}, (f"invalid C4 output: {exc}"[:300],))
    evidence: dict[str, object] = {
        "exit_code": code, "wall_s": round(wall, 3), "cold_wall_s": round(cold, 3), "size_bytes": save.stat().st_size,
    }
    if not isinstance(doc, ParseResult):
        evidence["error"] = doc.model_dump(mode="json")
        return Verdict("fail", evidence, (f"sae-parse exit {code}",))
    evidence.update(
        {
            "rss_peak_mb": round(doc.cost.rss_peak_bytes / 2**20, 1),
            "game_version": doc.meta.game_version,
            "date": str(doc.meta.date),
            "ironman": doc.meta.ironman,
            "god": doc.god.model_dump(mode="json") if doc.god else None,
            "countries_with_sid": sum(1 for c in doc.countries if c.sid is not None),
            "managed": sum(1 for c in doc.countries if c.managed),
        }
    )
    ok = code == 0 and wall <= PARSE_BUDGET_S and (doc.meta.ironman is True or not want_ironman)
    notes = (f"parsed in {wall:.2f} s (budget {PARSE_BUDGET_S} s); player: {evidence['god']}",)
    return Verdict("pass" if ok else "fail", evidence, notes)

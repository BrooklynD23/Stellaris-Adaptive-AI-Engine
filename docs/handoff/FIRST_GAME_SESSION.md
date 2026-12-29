# Your first Stellaris test session

**One question:** does the game load the SAE mod, and does the mod speak?

Think of a radio check before a trip. We are not testing whether the engine plays well. We only want to hear "hello" from inside the game. Everything else waits for that.

**Time:** about an hour, setup included `[estimate]`. You can stop after any step.
**Status:** every step that happens inside the game is UNVERIFIED. The commands below were rehearsed only with made-up log files on Linux, not on Windows and not with the game.
**You do the game parts.** The kit never starts Stellaris and never writes to its folders.

## 1. Set up once (PC, game closed)

1. Copy your `Documents\Paradox Interactive\Stellaris` folders `mod` and `save games` somewhere safe.
2. On GitHub open **Actions → ci**, pick the latest green run of the branch `feat/m0-on-off-verdict`, or a later run on `main` that includes it, and download `sae-m0-field-kit-windows` (GitHub keeps it 30 days). Do not use an older build: it has no `MOD:` line. Unzip it to a simple place such as `C:\sae-kit`, not inside a Stellaris folder.
3. Open PowerShell and run:
   ```powershell
   cd C:\sae-kit
   ```
   ```powershell
   powershell -NoProfile -ExecutionPolicy Bypass -File .\setup.ps1
   ```
   It lists what it will download and asks first. Answer `y`. If it then asks to add a folder to your PATH, answer `y` too.
4. It ends with a check-up. Each line starts with `PASS`, `WARN` or `FAIL`. If a line says `FAIL`, stop and send that line back. A `user-dir` warning means it did not find your Stellaris folder, or found two: see "If something goes wrong".
5. Close PowerShell, open a new one, and go back to the kit. The old window does not know the new `sae` command yet.
   ```powershell
   cd C:\sae-kit
   ```

## 2. Put the mod in place (game closed)

1. Run this. It writes one small file and tells you where to copy it.
   ```powershell
   sae m0 stage M0-2
   ```
2. Run this. Steps 2 and 3 of its output hold the two copy jobs with your real folder names. Do both.
   ```powershell
   sae m0 steps M0-2
   ```
3. Close the Stellaris launcher if it is open, then start it again. Make a new playset with **only** "SAE Adaptive Engine Bridge" in it, and select it.

Why alone? If a light does not come on, you want one bulb on the circuit, not twenty.

## 3. Play a few months (about 10 minutes)

1. Start the game. Write down the version and checksum from the main menu. SAE was written for 4.4; a newer version is fine to try.
2. In the settings, set autosave to **monthly**. In November it was every 6 months, and SAE needs monthly.
3. Start a new game: single player, **not Ironman**, small galaxy. Any empire.
4. Let at least 3 full months pass at normal speed, then save and quit to the desktop.

Do not start the game again before section 4: a new start is expected to clear the logs we need.

## 4. Read the answer (game closed)

First record the session. Put in what the main menu showed:
```powershell
sae m0 init --game-version "<version the menu shows>" --checksum "<checksum the menu shows>" --plugins none
```
Example only, with made-up values. Type what your menu shows:
```powershell
sae m0 init --game-version "4.6.2" --checksum "abcd" --plugins none
```
Example with a plugin:
```powershell
sae m0 init --game-version "4.6.2" --checksum "abcd" --plugins "Stellaris Multithreading 1.0.1" --error-filter off
```
If you use a performance plugin, give its name instead of `none` and add `--error-filter on` or `--error-filter off`: does it drop repeated lines from `error.log`? For Stellaris Performance Accelerator, "off" means both `error_log_dedup` and `scope_switch_err_dedup` are 0 in its ini (the first is on by default).

Then run both checks:
```powershell
sae m0 check M0-2
```
```powershell
sae m0 check M0-3
```

**The last line of each is the answer.** Both print the same one.

| Last line | What it means |
|---|---|
| `MOD: ON` | **The mod is alive.** SAE has its first real-game proof |
| `MOD: ON (silence check not done: ...)` | The mod spoke and nothing is wrong, but the tool could not compare the log with your save. The reason is in the brackets. Send it back |
| `MOD: ON, with problems: ...` | The mod speaks, but something is wrong: error lines, broken messages, it went quiet before your save, or a plugin hides errors. Send it back: a job for the agents |
| `MOD: OFF, because the mod never spoke (no SAE line in game.log)` | Most likely it was not switched on, as in November, or this is the wrong Stellaris folder. Check section 2 once; if it repeats, send it back |
| `MOD: UNKNOWN, because game.log was not found` (or `error.log`) | Wrong Stellaris folder |
| `MOD: UNKNOWN, because game.log could not be read` (or `error.log`) | Another program is holding the file. Close the game and run the check again |

Above that line each check shows `PASS`, `FAIL` or `INCONCLUSIVE`. M0-2 counts error lines, and a mod that is switched off makes none, so with a silent mod it says `INCONCLUSIVE`. A silent smoke alarm may only mean there is no battery. `HELLO` is the mod saying it started, and `HB` is one heartbeat per game month.

## 5. Send it back

```powershell
sae m0 summary
```
```powershell
sae m0 pack
```
The zip is in `C:\sae-kit`. It holds check results, dates, what you typed and possibly a few short log excerpts. It leaves out your saves and the full game log. It is built to remove your Windows user name and empire names; open the zip and check before you share it.

**Then stop.** A clear "no" is as useful as a "yes" here.

## If something goes wrong

| You see | Try |
|---|---|
| "sae is not recognized" | Open a new PowerShell window (section 1, step 5). If it stays, run `setup.ps1` again and answer `y` to the PATH question |
| A `user-dir` warning, or `MOD: UNKNOWN` | Your Documents folder may be in OneDrive. Add the folder right after `m0`, every time: `sae m0 --user-dir "D:\OneDrive\Documents\Paradox Interactive\Stellaris" check M0-3` |
| Windows blocks the script | Right-click the zip → Properties → Unblock, then unzip again |
| The launcher does not show the mod | Both copies must be there: the folder `mod\sae_bridge` and the file `mod\sae_bridge.mod` next to it. If both are there, stop and send it back: the file's path form is UNVERIFIED (A-01) |
| The game is newer than 4.4 | Carry on, and note the version. A failure may then come from the version, not the mod |

**To remove the mod:** delete `mod\sae_bridge` and `mod\sae_bridge.mod`, and switch back to your old playset. To remove the kit too, see step 7 in `C:\sae-kit\README.md`.

## What comes after a "yes"

The full test order is in [`tools/m0/README.md`](../../tools/m0/README.md) and every check is in [`docs/m0_checklist.md`](../m0_checklist.md). The next two are M0-5 (the mod reports real numbers about an AI empire) and M0-6 (the mod obeys an instruction). M0-8 is the one that shows whether the effect is strong enough to feel.

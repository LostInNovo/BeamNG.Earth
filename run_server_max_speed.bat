@echo off
rem BeamNG.Earth: start the world server tuned to build the world as fast as it can while you drive fast, at the
rem cost of some game frame rate. Double-click this instead of run_server.bat, then start BeamNG.drive.
rem (Not measured: change a number, drive the same road, and see if the loading line / roads keep up.)
cd /d "%~dp0"

rem Physical cores the world server may use (Auto is a quarter of your cores; it is never given more than half).
set BNGE_SERVER_CORES=8

rem While you drive and the world falls behind, the server borrows this share of the game's cores (default 0.25).
set BNGE_CATCHUP_LEND=0.5

rem Roads are planned this many seconds of driving ahead of you, and at most this many metres (defaults 30 and 5000).
set BNE_ROADS_LEAD_S=45
set BNE_ROADS_LEAD_M=7000

rem The catch-up borrowing only happens while the server runs below the game's priority. If you run it at the game's own
rem priority (Settings > Performance > World server priority: Normal, or "--nice 0" below), also allow it there:
rem set BNGE_CATCHUP_LEND_NORMAL=1

call run_server.bat %*

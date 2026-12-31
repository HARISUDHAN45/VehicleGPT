# VehicleGPT cockpit on Windows

Open http://127.0.0.1:5000/ on this laptop. The cockpit is a local viewer for recorded data. The road outside the windshield is an illustration, independent of recorded position or speed.

## Follow the changes

- Open .venv-win/cockpit-progress.txt for file updates, local HTTP timings and regression results. Close the activity console with Ctrl+C. The web server runs separately.
- Compare backup-cockpit-01/app.py with pi_backend/app.py and backup-cockpit-01/index.html with VehicleGPTInterface/index.html. The second backup folder, backup-cockpit-02, contains the intermediate state recovered after the connection dropped.
- pi_backend/insights.py contains history calculations, outlier checks and CAN decoding. VehicleGPTInterface/windshield.js draws the perspective road locally.
- The original CSV and model are read-only inputs. Existing query_telemetry.py is outside this app.py execution path.

## Ask a question

Choose a vehicle, then a date. All dates uses the entire recording for that vehicle. The latest reading is the last row after sorting by timestamp, preserving file order within a second. Two dates are available in the supplied CARLA file. The chart uses row spacing and keeps the high and low in each group of samples. Move over it for the timestamp. Recorded gaps can separate samples.

With Auto selected, local Llama chooses one of 18 predefined analysis plans. The server computes the answer from the selected rows. Each chat result shows the selected topic, analysis and elapsed time. If the model misunderstands, choose both Topic and View or use a quick button. Unsupported questions can still select a related topic. Use the vehicle and date selectors to specify scope.

- Try “What is my battery temperature?” or “Show my battery temperature trend”.
- Try “When did ADAS disengage?” and “Why did ADAS disengage?” to see the difference between history and explanation.
- Choose Trip summary to see measured values and changes. A flag is a recorded row. Multiple flags may describe a single event.
- Outliers use 1.5 times the interquartile range, with at least four samples. The separate 350 km/h passenger-car review threshold flags questionable recorded speeds. Neither check is a fault diagnosis.

## Optional recorded CAN input

The current import supports road speed only. The backend reads pi_backend/can_frames.jsonl at startup if present. Use one JSON object per line with a local timestamp in YYYY-MM-DD HH:MM:SS, an explicit vehicle ID, hexadecimal CAN ID and hexadecimal payload. Each combination of protocol, vehicle and CAN ID has a separate history. These are synthetic examples, both 80 km/h.

    {"timestamp":"2026-01-01 12:01:30","vehicle_id":"demo","can_id":"7E8","data":"03410D5000000000"}
    {"timestamp":"2026-01-01 12:01:30","vehicle_id":"demo","can_id":"18FEF103","data":"0000500000000000"}

OBD-II support is for standard 7E8–7EF single-frame speed responses to service 01 PID 0D. J1939 support is for PGN FEF1 wheel-based speed. Unsupported or malformed frames are skipped. The tests use in-memory examples. No live bus is attached and no frames are transmitted.

## Run and test from PowerShell

From C:\VehicleGPT, start only when there is no running instance. The first local inference runs during startup. Wait for Flask to print the localhost URL.

    .\.venv-win\Scripts\python.exe pi_backend\app.py

In a second terminal, run the checks against that server.

    .\.venv-win\Scripts\python.exe pi_backend\test_cockpit.py

Stop a foreground server with Ctrl+C. For a background instance, verify its listener and command line before stopping it. The command below shows the current process.

    $listener = Get-NetTCPConnection -State Listen -LocalAddress 127.0.0.1 -LocalPort 5000
    Get-CimInstance Win32_Process -Filter "ProcessId=$($listener.OwningProcess)" | Select-Object ProcessId, CommandLine

Only if it is the VehicleGPT pi_backend/app.py instance you want to stop, use the verified ID with Stop-Process -Id. Keep the project virtual environment and its compat folder together. The tested Windows wheel is llama-cpp-python 0.3.2 in .venv-win/compat.

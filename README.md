# VehicleGPT
### On-Device Vehicle Intelligence Using Small Language Models

VehicleGPT is a research prototype for software-defined vehicles (SDVs) that converts structured vehicle telemetry into natural-language answers. Instead of sending driving data to a cloud AI service, the system runs a compact language model locally and uses deterministic Python analytics to ground its responses in recorded measurements.

**[Explore the interactive project documentation](https://vehiclegpt-harisudhan.ruralpearl64.chatgpt.site)** · **[Source code](https://github.com/HARISUDHAN45/VehicleGPT)**

`Edge AI` · `Automotive Software` · `CARLA` · `Python` · `Flask` · `Llama 3.2`

> **Project status:** Functional prototype evaluated with recorded CARLA telemetry on Windows. Raspberry Pi is the intended edge deployment platform. The public documentation demonstrates the design and example interactions; it does not run the local inference service.

---

## Table of contents
- [Problem statement](#problem-statement)
- [Proposed solution](#proposed-solution)
- [System architecture](#system-architecture)
- [How VehicleGPT works](#how-vehiclegpt-works)
- [Key features](#key-features)
- [Telemetry schema](#telemetry-schema)
- [Technology stack](#technology-stack)
- [Repository structure](#repository-structure)
- [Installation and execution](#installation-and-execution)
- [Live CARLA and Raspberry Pi workflow](#live-carla-and-raspberry-pi-workflow)
- [API reference](#api-reference)
- [Testing and validation](#testing-and-validation)
- [Design decisions and limitations](#design-decisions-and-limitations)
- [Future scope](#future-scope)
- [Project team](#project-team)

## Problem statement

Modern vehicles generate continuous information about their speed, battery, estimated driving range, driver controls, safety systems and diagnostic trouble codes (DTCs). However, interpreting this data typically requires dedicated diagnostic software or technical knowledge. A driver may know that the vehicle's range has dropped, but may not know which telemetry signals to examine.

Cloud-based AI introduces additional considerations: network availability, response latency, operating cost and the privacy of vehicle data. An embedded platform also has limited memory and computing resources compared with a cloud server.

The goal of VehicleGPT is to explore whether a lightweight local language model, combined with structured analytics, can make vehicle information more accessible without giving the AI control over the vehicle.

## Proposed solution

VehicleGPT uses a hybrid architecture that divides the workload between conventional software and a small language model:

- **Python** performs data retrieval, filtering, event counting and numerical calculations.
- **Llama 3.2 1B Instruct** interprets natural-language questions and generates responses constrained by the retrieved evidence.
- **Flask** connects the analytics and inference pipeline to a browser-based cockpit.
- **CARLA** provides simulated vehicle telemetry for experimentation without requiring access to a physical vehicle.

This separates numerical correctness from natural-language generation. The language model is not expected to calculate every value from a raw dataset or guess the cause of an unrecorded fault.

## System architecture

```mermaid
flowchart LR
    subgraph GPU["Simulation host"]
        CARLA["CARLA Simulator"]
        Stream["Python telemetry streamer"]
        CARLA -->|"Python API / TCP 2000"| Stream
    end
    subgraph Edge["Local edge host or development laptop"]
        Receiver["Flask ingestion service"]
        CSV["Recorded telemetry CSV"]
        API["VehicleGPT Flask API"]
        Planner["Local Llama query planner"]
        Analytics["Deterministic Python analytics"]
        Writer["Evidence-constrained response generation"]
        Validate["Response validation"]
        Receiver --> CSV
        API --> Planner
        Planner --> Analytics
        CSV --> Analytics
        Analytics --> Writer
        Writer --> Validate
        Validate --> API
    end
    Stream -->|"HTTP POST /telemetry :5000"| Receiver
    Dashboard["Browser cockpit"] -->|"Natural-language question"| API
    API -->|"Answer and telemetry"| Dashboard
```

The original design separates the simulator and edge host across a local-area network. For development, the analytics, language model and dashboard can run together on a Windows laptop using recorded CSV data.

**Important:** the CARLA Python API connects to the simulator on port 2000; telemetry is forwarded to the receiver using HTTP on port 5000. These are different connections.

## How VehicleGPT works

### 1. Simulate and collect telemetry
The Python streamer connects to the CARLA world, attaches to an existing simulated vehicle or creates a test vehicle, and collects properties such as velocity, location and controls. It also produces simplified battery, range, environment and ADAS-related values for the prototype. These derived values are simulations, not measurements from a real battery or automotive ECU.

The loop attempts to collect and forward data approximately every 100 ms, with actual throughput depending on the simulator and network.

### 2. Transfer and store data
The streamer sends a JSON payload to the Flask ingestion service across the local network. The receiver appends measurements to a CSV file. The analytics backend can load this recording and recognize newly appended complete rows.

### 3. Interpret the driver's question
When someone asks a question, the local model identifies the requested telemetry signals and analysis operation. The output is restricted to a defined query-plan grammar rather than unrestricted executable code.

For example, a question about vehicle speed and remaining charge can become a latest-reading query for two signals.

### 4. Retrieve and calculate relevant evidence
Python selects the appropriate vehicle and date, then computes the requested result using the recording. Depending on the question, this may include the latest measurement, a trend, event transitions, an outlier or a trip summary.

This stage distinguishes flagged telemetry rows from observed event transitions. Missing signals and recording gaps limit what the system can conclude.

### 5. Generate and validate the answer
The local model turns the retrieved facts into a concise response. Constrained generation and an additional validation step help reduce unsupported output. If the requested information is absent or the model is unable to produce a reliable answer, the system avoids presenting an invented measurement.

### 6. Display the response
The Flask API returns the result to the cockpit interface. The dashboard displays telemetry gauges, time-series information, vehicle/date selection and the natural-language assistant.

The windshield visual is a decorative cockpit illustration; it is not a reconstruction of the recorded vehicle's position or a live driving display.

## Key features

| Feature | Description |
| --- | --- |
| Local inference | Runs a quantized language model on the host CPU without a cloud inference API. |
| Natural-language queries | Translates driver questions into structured telemetry analysis. |
| Multi-signal retrieval | Supports combinations such as speed, charge, estimated range and temperature. |
| Vehicle and date filtering | Restricts evidence to the chosen vehicle and available recording date. |
| Historical analytics | Examines trends, changes, events and trip summaries. |
| Anomaly review | Identifies unusual recorded values for inspection; does not diagnose physical faults. |
| ADAS and DTC information | Reports recorded status, event evidence and diagnostic codes. |
| Missing-data awareness | Avoids inferring a specific cause from absent camera, CAN-delay or override measurements. |
| Recorded CAN support | Includes limited OBD-II and J1939 road-speed decoding for supplied frame recordings. |
| Read-only interface | AI queries inspect data; there is no vehicle-actuation API. |

## Telemetry schema

The ingestion service records 18 fields in CSV format:

| Category | Fields | Purpose |
| --- | --- | --- |
| Identification | `timestamp`, `vehicle_id` | Identify and order each measurement. |
| Motion and control | `speed_kmh`, `throttle`, `steer`, `brake`, `gear` | Represent vehicle motion and simulated controls. |
| Position | `location_x`, `location_y`, `location_z` | Store CARLA coordinates, not geographic GPS coordinates. |
| Battery and range | `battery_soc_pct`, `battery_temp_c`, `energy_consumption_kwh`, `estimated_range_km` | Represent simulated energy and range information. |
| Safety and diagnostics | `adas_status`, `adas_disengagement_flag`, `active_dtc` | Track simulated ADAS and fault-code information. |
| Driving environment | `driving_environment` | Store the prototype's inferred city/highway label. |

At minimum, the recording reader requires unique column names and valid `timestamp` and `vehicle_id` fields. Questions about other signals require their corresponding columns. The historical recording used for development is deliberately excluded from the public repository.

### Example questions
- What is my current speed and remaining battery percentage?
- How much range is left, and what is my battery temperature?
- How has battery temperature changed over the available recording?
- When did ADAS disengage?
- Are there any active diagnostic trouble codes?
- Are there unusual speed readings in this recording?

Responses are based on the selected recording and may vary with its available signals and timestamps. A historical value is not necessarily the vehicle's present physical state.

## Technology stack

| Layer | Technology |
| --- | --- |
| Vehicle simulation | CARLA Simulator and its Python API |
| Telemetry transport | Local Ethernet/LAN, TCP and HTTP JSON |
| Ingestion and data processing | Python, Flask, CSV |
| Language model | Meta Llama 3.2 1B Instruct, Q4_K_M GGUF |
| Inference runtime | llama-cpp-python (CPU inference) |
| Frontend | HTML, CSS, JavaScript |
| Development environment | Python 3.11, Windows, VS Code |
| Target edge platform | Raspberry Pi |
| Documentation hosting | ChatGPT Sites |

**Why a quantized model?** The Q4_K_M representation reduces the memory needed for model weights compared with full-precision weights. The local runtime uses a 2,048-token context window and CPU inference. Actual memory consumption also depends on runtime buffers, operating system overhead and the model build, so the model file size is not a guarantee of total device memory usage.

## Repository structure

```text
VehicleGPT/
├── gpu_engine/
│   └── stream_telemetry.py       # CARLA collection and HTTP forwarding
├── pi_backend/
│   ├── app.py                    # Local Flask dashboard and query API
│   ├── insights.py               # CSV reading, filtering and analytics
│   ├── query_telemetry.py        # Local query planning and answer generation
│   ├── live_server.py            # Telemetry ingestion server
│   ├── benchmark_vehicle_gpt.py  # Earlier benchmark experiment
│   └── test_cockpit.py           # Recorded-data and API regression checks
├── VehicleGPTInterface/
│   ├── index.html                # Cockpit dashboard
│   └── windshield.js            # Decorative windshield renderer
├── COCKPIT-WINDOWS.md            # Windows development notes
├── .gitignore
└── README.md
```

Model weights, original recordings, virtual environments, logs and the copied CARLA PythonAPI directory are intentionally not committed. Download the model and obtain or generate telemetry separately.

## Installation and execution

### Prerequisites
- Git and Python 3.11 (64-bit recommended).
- Sufficient memory and disk space to load a local GGUF model.
- Flask 3.1 or later and a CPU-compatible llama-cpp-python installation.
- CARLA is **optional** for recorded-data mode. It is required only when generating new simulator telemetry.

### Step 1: Clone the repository

Open PowerShell on Windows:

```powershell
git clone https://github.com/HARISUDHAN45/VehicleGPT.git
cd VehicleGPT
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install "Flask>=3.1,<4"
python -m pip install llama-cpp-python
```

If llama-cpp-python requires a compiler or fails with an illegal-instruction error, use the CPU-compatible build instructions in its [official repository](https://github.com/abetlen/llama-cpp-python). A Windows compatibility build of version 0.3.2 was used during development; the appropriate wheel depends on Python and CPU architecture. These are fresh-install instructions, not a guarantee that every platform has a compatible prebuilt wheel.

### Step 2: Obtain the model

Download a compatible [Llama-3.2-1B-Instruct-Q4_K_M.gguf](https://huggingface.co/bartowski/Llama-3.2-1B-Instruct-GGUF/blob/main/Llama-3.2-1B-Instruct-Q4_K_M.gguf) under the model's applicable terms.

Create `pi_backend/models/` and save the GGUF file at:

```text
pi_backend/models/Llama-3.2-1B-Instruct-Q4_K_M.gguf
```

Alternatively, set the path to the actual GGUF file without moving it:

```powershell
$env:VEHICLEGPT_MODEL = "C:\path\to\Llama-3.2-1B-Instruct-Q4_K_M.gguf"
```

### Step 3: Prepare telemetry

Option A: copy a compatible recording into `pi_backend/live_vehicle_telemetry.csv`. Keep the full timestamp and vehicle ID columns and any metrics to be queried.

Option B: create a small **synthetic demo** to explore the dashboard without CARLA or access to the original recording:

```powershell
@'
timestamp,vehicle_id,speed_kmh,throttle,steer,brake,gear,location_x,location_y,location_z,battery_soc_pct,battery_temp_c,energy_consumption_kwh,estimated_range_km,adas_status,adas_disengagement_flag,active_dtc,driving_environment
2026-12-01 10:00:00,demo,30,0.20,0,0,1,0,0,0,80,28,0.17,336,ACTIVE,0,NONE,CITY
2026-12-01 10:00:01,demo,40,0.35,0,0,1,10,0,0,79.9,29,0.19,335.6,ACTIVE,0,NONE,CITY
2026-12-01 10:00:02,demo,25,0,0,0.6,1,18,0,0,79.8,30,0.15,335.2,DISENGAGED,1,C1A00_ADAS_DISENGAGED,CITY
'@ | Set-Content -Encoding utf8 pi_backend/demo_vehicle_telemetry.csv
$env:VEHICLEGPT_CSV = (Resolve-Path pi_backend/demo_vehicle_telemetry.csv).Path
```

This is an illustrative three-row dataset, not a recorded test or a benchmark. It does not replace an existing recording.

### Step 4: Start VehicleGPT

From the repository root, in the same terminal:

```powershell
python pi_backend/app.py
```

Once the local model loads and Flask starts, open [http://127.0.0.1:5000/](http://127.0.0.1:5000/).

Select a vehicle and date, then enter a question. For the synthetic demo, ask about speed and remaining charge; the last row contains **25 km/h** and **79.8%**. Model output is best assessed against those known input values.

### Configuration

| Environment variable | Default or purpose |
| --- | --- |
| `VEHICLEGPT_MODEL` | GGUF path under `pi_backend/models/`. |
| `VEHICLEGPT_CSV` | `pi_backend/live_vehicle_telemetry.csv`. |
| `VEHICLEGPT_CAN` | Optional `can_frames.jsonl` alongside the recording. |
| `VEHICLEGPT_PORT` | Local API port; default 5000. |
| `VEHICLEGPT_N_THREADS` | CPU thread count for inference; defaults vary by platform. |
| `VEHICLEGPT_MAX_AGE_SECONDS` | Recorded-data freshness threshold; default 120 seconds. |

These settings are read from the process environment. Set them before starting the application. No cloud API key is required for local inference.

See [Windows development notes](COCKPIT-WINDOWS.md) for additional context about the earlier cockpit build and compatibility environment.

## Live CARLA and Raspberry Pi workflow

This is an optional integration path based on the original LAN setup, not a requirement for the standalone recorded-data demo.

### Simulation host
1. Install and start CARLA following its [official quick-start guide](https://carla.readthedocs.io/en/latest/start_quickstart/).
2. Install the CARLA Python client matching the simulator release and the `requests` package in its Python environment.
3. Set `PI_IP` in `gpu_engine/stream_telemetry.py` to the edge host's LAN IPv4 address. Use only a trusted, private network.
4. Once the receiver is listening, run the streamer from the simulation host:

```powershell
python gpu_engine/stream_telemetry.py
```

The script connects to CARLA at localhost:2000 and forwards JSON to the receiver at its configured address and port.

### Edge host
On the Raspberry Pi or another trusted host, install compatible Python dependencies and configure the model:

```bash
cd VehicleGPT/pi_backend
python live_server.py
```

The receiver listens on port 5000 and appends data to `live_vehicle_telemetry.csv` in its working directory. Its ingestion endpoint is intended for controlled simulator experiments: it is not authenticated, encrypted or suitable for exposure to the public internet.

In a separate terminal on the same edge host, run the query service on a different port:

```bash
cd VehicleGPT
export VEHICLEGPT_PORT=5001
python pi_backend/app.py
```

Open `http://127.0.0.1:5001/` using a browser on that host. The inference service deliberately listens on loopback, not on the public network. This also prevents a conflict with the telemetry receiver on port 5000.

The current source still requires testing of uninterrupted live ingestion and inference performance on the intended Raspberry Pi hardware.

## API reference

| Service | Method | Endpoint | Function |
| --- | --- | --- | --- |
| Local cockpit | GET | `/` | Serve the dashboard. |
| Local cockpit | GET | `/api/telemetry` | Return a selected vehicle/date snapshot and chart data. |
| Local cockpit | POST | `/api/query` | Answer a natural-language question. |
| Ingestion | GET | `/` | Receiver health/status check. |
| Ingestion | POST | `/telemetry` | Append a simulator JSON record to CSV. |

The local API accepts a `query` string and optional `vehicle_id`, `date`, `topic` and `mode` selections. A question must be between 1 and 300 characters.

Example request in PowerShell, using the synthetic demo data:

```powershell
$body = @{
  vehicle_id = "demo"
  date = "2026-12-01"
  query = "What is my current speed and remaining battery?"
} | ConvertTo-Json

Invoke-RestMethod -Method Post `
  -Uri "http://127.0.0.1:5000/api/query" `
  -ContentType "application/json" -Body $body
```

Review the returned response, vehicle ID, timestamp and selected analysis. Invalid selections and unavailable recordings receive error responses rather than being treated as valid telemetry.

## Testing and validation

VehicleGPT was developed and evaluated with simulated, recorded data. The following areas are covered by the existing development/regression checks:

| Evaluation area | Purpose |
| --- | --- |
| Telemetry accuracy | Compare current displayed values and chart extrema with the original CSV. |
| Vehicle/date isolation | Prevent records from another selected vehicle or date from being returned as evidence. |
| Historical events | Distinguish recorded ADAS flags from observed changes in status. |
| Missing signals | Check behavior when measurements required for a conclusion are absent. |
| Synthetic CAN frames | Test limited OBD-II PID 0D and J1939 wheel-speed decoding. |
| API input handling | Check unknown vehicles, unavailable dates and invalid requests. |

With the original development recording in place and the local server running at port 5000, the existing test script can be executed from a second terminal:

```powershell
python pi_backend/test_cockpit.py
```

The current script contains vehicle IDs and dates from the original recording as well as expectations from an earlier query interface. It needs adapting for a new recording or a changed response format. The three-row synthetic demo is useful for manual testing, but does not satisfy that dataset-specific regression suite.

The earlier `benchmark_vehicle_gpt.py` is retained for reference. It measures latency and model output for a different prompting pipeline and uses the POSIX `resource` module. Its results should not be presented as benchmarks of the current Windows API.

**Performance evaluation:** the latest Windows prototype has demonstrated local query responses grounded in recorded telemetry, but latency varies by question and model processing. A consistent sub-two-second response time and a total 2 GB ARM memory envelope remain optimization targets, not verified claims for this release.

## Design decisions and limitations

- **CPU-friendly inference:** no dedicated GPU is required by the local Llama runtime. CARLA simulation has separate graphics requirements.
- **Structured evidence:** Python handles arithmetic and event retrieval; the model interprets and expresses facts. Constraining the output reduces unsupported generation but cannot guarantee universally correct answers.
- **Data availability:** simulated battery and fault information is not equivalent to real ECU measurements. Camera drop, bus latency and distinct driver-override causes cannot be established when their measurements are absent.
- **Limited protocol integration:** the recorded CAN reader supports specific road-speed examples. Full CAN-FD, SOME/IP, VHAL and real automotive ECU integration are future work.
- **Privacy boundary:** local inference does not require sending telemetry to a cloud model. The LAN receiver intentionally targets a trusted lab network, not a production-secured vehicle.
- **Safety boundary:** the AI dashboard is an observational tool and provides no real-vehicle control endpoint. It is not certified for safety-critical decisions, maintenance diagnosis or road use.
- **Deployment boundary:** the public documentation is a static interactive presentation. Actual telemetry and local inference remain on the host running the software.

## Future scope

- Benchmark the current pipeline on Raspberry Pi, including cold/warm latency, memory usage and CPU load.
- Add a reproducible automated test suite with synthetic fixtures and a broader question set.
- Validate real sensor and automotive bus integrations, with explicit permission and read-only isolation.
- Investigate efficient indexed storage and retention for longer recordings.
- Improve natural-language planning for ambiguous questions and multiple simultaneous signals.
- Add stronger ingestion validation, authentication and transport security for non-lab use.
- Improve accessibility and cockpit interaction, including optional local voice input.

## Project team

- [Harisudhan S](https://github.com/HARISUDHAN45) — repository owner
- [Ajay](https://github.com/ajaysanjeev) — collaborator
- [Dharanish A](https://github.com/Dharanish2504) — collaborator

### References and acknowledgements

- [CARLA Simulator](https://carla.org/) — vehicle simulation
- [Meta Llama 3.2 1B Instruct](https://huggingface.co/meta-llama/Llama-3.2-1B-Instruct) — base language model
- [llama.cpp](https://github.com/ggml-org/llama.cpp) and [llama-cpp-python](https://github.com/abetlen/llama-cpp-python) — local inference
- [Flask](https://flask.palletsprojects.com/) — web API

Model weights and external software remain subject to their respective license terms.

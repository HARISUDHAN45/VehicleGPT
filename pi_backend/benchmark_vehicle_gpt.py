import os
import resource
import time
from llama_cpp import Llama
import pandas as pd

# File & Model Configuration
CSV_FILE = "live_vehicle_telemetry.csv"
MODEL_PATH = os.path.expanduser(
    "~/vehicle_gpt/models/Llama-3.2-1B-Instruct-Q4_K_M.gguf"
)
RESULT_FILE = "vehicle_ai_benchmark_results.csv"

# Model Parameters
N_CTX = 2048
N_THREADS = 4
MAX_TOKENS = 60

# 1. Standard Telemetry Queries (Valid telemetry lookups & diagnostic reasoning)
TEST_QUERIES = [
    "Why did my driving range drop?",
    "What is the current battery state of charge?",
    "What is the average battery temperature?",
    "What is the average vehicle speed?",
    "What was the maximum recorded vehicle speed?",
    "What is the average throttle value?",
    "Were there any ADAS disengagement records?",
    "How many records show ADAS disengagement?",
    "Are there any active DTC fault codes?",
    "List the active DTC codes recorded in the telemetry.",
]

# 2. Missing Data Guardrail Queries (Must trigger zero-hallucination safety fallback)
MISSING_DATA_QUERIES = [
    "What is the engine oil pressure?",
    "What is the engine coolant temperature?",
    "Compare energy consumption between city and highway driving.",
]


def retrieve_telemetry_context(df):
  """Builds a structured telemetry summary with aligned metric names and synonyms."""
  summary_lines = []

  # Vehicle Speed
  speed_col = (
      "speed_kmh"
      if "speed_kmh" in df.columns
      else ("speed" if "speed" in df.columns else None)
  )
  if speed_col:
    df[speed_col] = pd.to_numeric(df[speed_col], errors="coerce")
    summary_lines.append(
        f"- Vehicle Speed: Average {df[speed_col].mean():.2f} km/h, Maximum"
        f" {df[speed_col].max():.2f} km/h"
    )

  # Throttle
  if "throttle" in df.columns:
    df["throttle"] = pd.to_numeric(df["throttle"], errors="coerce")
    summary_lines.append(f"- Average Throttle Value: {df['throttle'].mean():.3f}")

  # Battery State of Charge (SOC)
  if "battery_soc_pct" in df.columns:
    df["battery_soc_pct"] = pd.to_numeric(
        df["battery_soc_pct"], errors="coerce"
    )
    valid_soc = df["battery_soc_pct"].dropna()
    soc_val = valid_soc.iloc[-1] if not valid_soc.empty else 0.0
    summary_lines.append(
        f"- Current Battery State of Charge (SOC): {soc_val:.2f}%"
    )

  # Driving Range
  if "estimated_range_km" in df.columns:
    df["estimated_range_km"] = pd.to_numeric(
        df["estimated_range_km"], errors="coerce"
    )
    valid_range = df["estimated_range_km"].dropna()
    range_val = valid_range.iloc[-1] if not valid_range.empty else 0.0
    summary_lines.append(
        f"- Driving Range / Estimated Range: {range_val:.2f} km"
    )

  # Battery Temperature
  if "battery_temp_c" in df.columns:
    df["battery_temp_c"] = pd.to_numeric(df["battery_temp_c"], errors="coerce")
    summary_lines.append(
        "- Battery Temperature:"
        f" Average {df['battery_temp_c'].mean():.2f}°C, Maximum"
        f" {df['battery_temp_c'].max():.2f}°C"
    )

  # ADAS Disengagements
  if "adas_disengagement_flag" in df.columns:
    df["adas_disengagement_flag"] = pd.to_numeric(
        df["adas_disengagement_flag"], errors="coerce"
    )
    disengagements = df[df["adas_disengagement_flag"] == 1]
    summary_lines.append(
        "- ADAS Disengagements:"
        f" {len(disengagements)} record(s) show ADAS disengagement."
    )

  # Active DTC Fault Codes
  if "active_dtc" in df.columns:
    dtcs = df[
        df["active_dtc"].notna()
        & (df["active_dtc"].astype(str).str.upper() != "NONE")
    ]["active_dtc"].unique()
    dtc_str = ", ".join(list(dtcs)) if len(dtcs) > 0 else "NONE"
    summary_lines.append(f"- Active DTC Fault Codes: {dtc_str}")

  return "\n".join(summary_lines)


def run_benchmark():
  print("==================================================")
  print(" Initializing VehicleGPT Edge AI Benchmark Suite")
  print("==================================================")

  if not os.path.exists(CSV_FILE):
    print(
        f"ERROR: '{CSV_FILE}' not found in current directory"
        f" ({os.getcwd()})."
    )
    return

  if not os.path.exists(MODEL_PATH):
    print(f"ERROR: Model file not found at '{MODEL_PATH}'.")
    return

  print(f"Loading telemetry context from {CSV_FILE}...")
  df = pd.read_csv(CSV_FILE)
  context = retrieve_telemetry_context(df)
  print(f"Loaded {len(df)} telemetry frames.\n")
  print("--- Telemetry Context Summary ---")
  print(context)
  print("---------------------------------\n")

  print(f"Loading SLM model from {MODEL_PATH}...")
  llm = Llama(
      model_path=MODEL_PATH,
      n_ctx=N_CTX,
      n_threads=N_THREADS,
      verbose=False,
  )
  print("VehicleGPT AI Engine Ready!\n")

  all_tests = [("Standard", q) for q in TEST_QUERIES] + [
      ("Hallucination", q) for q in MISSING_DATA_QUERIES
  ]

  results = []

  for idx, (category, query) in enumerate(all_tests, 1):
    prompt = f"""<|start_header_id|>system<|end_header_id|>

You are VehicleGPT, an on-device vehicle diagnostic assistant.
Answer the question directly using ONLY the Vehicle Telemetry Summary below.

Rules:
1. State the requested value or fact directly from the summary.
2. If the metric is not present in the summary (e.g. oil pressure, coolant temp, energy consumption), reply strictly: "Information unavailable in vehicle telemetry context."
3. Keep responses concise and under 25 words.<|eot_id|><|start_header_id|>user<|end_header_id|>

Vehicle Telemetry Summary:
{context}

Question: {query}<|eot_id|><|start_header_id|>assistant<|end_header_id|>

"""
    start_time = time.perf_counter()

    output = llm(
        prompt,
        max_tokens=MAX_TOKENS,
        temperature=0.0,
        stop=["<|eot_id|>", "<|eom_id|>"],
    )

    end_time = time.perf_counter()

    latency_sec = end_time - start_time

    # FIXED: Accessing index [0] inside the choices list prevents TypeError
    response_text = output["choices"][0]["text"].strip()
    token_count = output["usage"]["completion_tokens"]
    prompt_tokens = output["usage"]["prompt_tokens"]
    peak_mem_mb = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024

    results.append({
        "Category": category,
        "Query": query,
        "Latency_sec": round(latency_sec, 3),
        "Prompt_Tokens": prompt_tokens,
        "Generated_Tokens": token_count,
        "Peak_RAM_MB": round(peak_mem_mb, 2),
        "Response": response_text,
    })

    print(f"[{idx}/{len(all_tests)}] ({category}) '{query}'")
    print(f" -> Latency: {latency_sec:.2f}s | Response: {response_text}\n")

  df_results = pd.DataFrame(results)
  df_results.to_csv(RESULT_FILE, index=False)
  print("==================================================")
  print(f" Benchmark Complete! Results saved to {RESULT_FILE}")
  print("==================================================")


if __name__ == "__main__":
  run_benchmark()

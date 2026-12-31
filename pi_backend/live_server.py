import csv
import os
from datetime import datetime
from flask import Flask, jsonify, request

app = Flask(__name__)

CSV_FILE = "live_vehicle_telemetry.csv"

HEADERS = [
    "timestamp",
    "vehicle_id",
    "speed_kmh",
    "throttle",
    "steer",
    "brake",
    "gear",
    "location_x",
    "location_y",
    "location_z",
    "battery_soc_pct",
    "battery_temp_c",
    "energy_consumption_kwh",
    "estimated_range_km",
    "adas_status",
    "adas_disengagement_flag",
    "active_dtc",
    "driving_environment",
]

# Create CSV header if file doesn't exist
if not os.path.exists(CSV_FILE):
  with open(CSV_FILE, mode="w", newline="") as f:
    writer = csv.writer(f)
    writer.writerow(HEADERS)


@app.route("/telemetry", methods=["POST"])
def receive_telemetry():
  try:
    data = request.get_json()
    if not data:
      return jsonify({"status": "error", "message": "No JSON payload"}), 400

    row = [
        data.get("timestamp", datetime.now().isoformat()),
        data.get("vehicle_id", "EgoVehicle"),
        data.get("speed_kmh", 0.0),
        data.get("throttle", 0.0),
        data.get("steer", 0.0),
        data.get("brake", 0.0),
        data.get("gear", 1),
        data.get("location_x", 0.0),
        data.get("location_y", 0.0),
        data.get("location_z", 0.0),
        data.get("battery_soc_pct", 100.0),
        data.get("battery_temp_c", 25.0),
        data.get("energy_consumption_kwh", 0.0),
        data.get("estimated_range_km", 400.0),
        data.get("adas_status", "ACTIVE"),
        data.get("adas_disengagement_flag", 0),
        data.get("active_dtc", "NONE"),
        data.get("driving_environment", "CITY"),
    ]

    with open(CSV_FILE, mode="a", newline="") as f:
      writer = csv.writer(f)
      writer.writerow(row)

    # Clean terminal display mapping directly to data fields
    print(
        f"-> Logged | Speed: {data.get('speed_kmh', 0.0):5.1f} km/h | Throttle:"
        f" {data.get('throttle', 0.0):.2f} | SOC:"
        f" {data.get('battery_soc_pct', 100.0):5.1f}% | Range:"
        f" {data.get('estimated_range_km', 400.0)} km | ADAS:"
        f" {data.get('adas_status', 'ACTIVE')} | DTC:"
        f" {data.get('active_dtc', 'NONE')}"
    )

    return jsonify({"status": "success"}), 200

  except Exception as e:
    print(f"Error receiving frame: {e}")
    return jsonify({"status": "error", "message": str(e)}), 500


@app.route("/", methods=["GET"])
def health_check():
  return jsonify(
      {"status": "active", "service": "VehicleGPT Edge Ingestion Server"}
  )


if __name__ == "__main__":
  app.run(host="0.0.0.0", port=5000, debug=False)

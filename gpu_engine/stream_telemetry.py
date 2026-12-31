import math
import random
import time
import carla
import requests

# Define IP and Port separately so Python builds the web address dynamically
PI_IP = "192.168.1.20"
PORT = "5000"
ENDPOINT = "/telemetry"
 
PI_URL = "http://" + PI_IP + ":" + PORT + ENDPOINT

# Simulated Vehicle State (Persistent across continuous 10 Hz streaming loop)
battery_soc = 98.5       # Battery State of Charge (%)
battery_temp = 28.0      # Battery Temperature (°C)
total_distance_km = 0.0
last_time = time.time()


def get_vehicle_speed(vehicle):
    """Calculate speed in km/h from 3D velocity vector."""
    vel = vehicle.get_velocity()
    return 3.6 * math.sqrt(vel.x**2 + vel.y**2 + vel.z**2)


def main():
    global battery_soc, battery_temp, total_distance_km, last_time

    print("Connecting to CARLA simulator server on localhost:2000...")

    try:
        client = carla.Client("localhost", 2000)
        client.set_timeout(10.0)

        world = client.get_world()

        print("Successfully connected to CARLA!")

        # Retrieve all vehicles currently spawned in the simulation
        vehicles = world.get_actors().filter("vehicle.*")

        if len(vehicles) > 0:
            vehicle = vehicles[0]

            # Access first active vehicle
            print(
                f"Attached to active vehicle: {vehicle.type_id} (ID: {vehicle.id})"
            )

        else:
            print("No active vehicle found. Spawning Model 3 test vehicle...")

            blueprint_library = world.get_blueprint_library()
            bp = blueprint_library.filter("vehicle.tesla.model3")[0]

            spawn_points = world.get_map().get_spawn_points()

            spawn_point = (
                spawn_points[0]
                if spawn_points
                else carla.Transform(carla.Location(x=0, y=0, z=2))
            )

            vehicle = world.spawn_actor(bp, spawn_point)
            vehicle.set_autopilot(True)

            print(f"Spawned {vehicle.type_id} on autopilot.")

        print(f"\nStreaming 18 Telemetry Signals to Raspberry Pi ({PI_URL})...")
        print("Press Ctrl+C to stop streaming.\n")

        session = requests.Session()

        while True:
            current_time = time.time()
            dt = current_time - last_time
            last_time = current_time

            transform = vehicle.get_transform()
            control = vehicle.get_control()
            speed_kmh = get_vehicle_speed(vehicle)

            # --- 1. Powertrain & EV Battery Simulation ---

            # Distance traveled in km during this frame
            distance_step = (speed_kmh / 3600.0) * dt
            total_distance_km += distance_step

            # Consumption rate increases at higher speeds and heavy throttle
            base_consumption = 0.18  # kWh / km

            speed_factor = (
                (speed_kmh / 50.0) ** 1.5 if speed_kmh > 0 else 0.05
            )

            energy_kwh = (
                base_consumption
                * (1 + 0.5 * control.throttle)
                * max(0.1, speed_factor)
            )

            # Drain SOC proportionally
            battery_soc = max(
                0.0,
                battery_soc - (energy_kwh * distance_step * 0.5)
            )

            # Battery heating model (heats up during fast driving / heavy throttle)
            if speed_kmh > 70 or control.throttle > 0.7:
                battery_temp = min(60.0, battery_temp + 0.05 * dt)
            else:
                battery_temp = max(25.0, battery_temp - 0.02 * dt)

            estimated_range = round((battery_soc / 100.0) * 420.0, 1)

            # --- 2. ADAS & Safety Event Detection ---

            # Trigger ADAS Disengagement flag if driver manually overrides steering/brake or hard brake occurs
            adas_disengaged = (
                1
                if (
                    control.brake > 0.4
                    or abs(control.steer) > 0.55
                    or (speed_kmh > 80 and control.brake > 0.2)
                )
                else 0
            )

            adas_status = (
                "DISENGAGED" if adas_disengaged == 1 else "ACTIVE"
            )

            # --- 3. Environment & Diagnostic Fault Codes (DTC) ---

            environment = "HIGHWAY" if speed_kmh >= 60.0 else "CITY"

            active_dtc = "NONE"

            if battery_temp > 45.0:
                active_dtc = "P0A7F_BATTERY_OVERHEAT"

            elif speed_kmh > 110.0:
                active_dtc = "P0219_OVERSPEED_WARNING"

            elif adas_disengaged == 1:
                active_dtc = "C1A00_ADAS_DISENGAGED"

            payload = {
                "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
                "vehicle_id": str(vehicle.id),
                "speed_kmh": round(speed_kmh, 2),
                "throttle": round(control.throttle, 2),
                "steer": round(control.steer, 2),
                "brake": round(control.brake, 2),
                "gear": control.gear,
                "location_x": round(transform.location.x, 2),
                "location_y": round(transform.location.y, 2),
                "location_z": round(transform.location.z, 2),
                "battery_soc_pct": round(battery_soc, 2),
                "battery_temp_c": round(battery_temp, 1),
                "energy_consumption_kwh": round(energy_kwh, 3),
                "estimated_range_km": estimated_range,
                "adas_status": adas_status,
                "adas_disengagement_flag": adas_disengaged,
                "active_dtc": active_dtc,
                "driving_environment": environment,
            }

            try:
                response = session.post(
                    PI_URL,
                    json=payload,
                    timeout=1.0
                )

                if response.status_code == 200:
                    print(
                        f"-> Sent Frame | Speed: {speed_kmh:5.1f} km/h | SOC:"
                        f" {battery_soc:5.1f}% | Temp: {battery_temp:4.1f}°C | ADAS:"
                        f" {adas_status} | DTC: {active_dtc}"
                    )

                else:
                    print(
                        f"Server returned status {response.status_code}"
                    )

            except requests.exceptions.RequestException as err:
                print(f"Waiting for Pi server connection... ({err})")

            time.sleep(0.1)

    except KeyboardInterrupt:
        print("\nTelemetry streaming stopped by user.")

    except Exception as e:
        print(f"CARLA connection error: {e}")


if __name__ == "__main__":
    main() 
"""Loopback-only VehicleGPT API for Windows development and Raspberry Pi.

The receiver is a separate service. If it owns port 5000 on the Pi, use
VEHICLEGPT_PORT=5001 here and point VEHICLEGPT_CSV to its output.
"""
import os
from pathlib import Path

from flask import Flask, jsonify, request, send_file

from insights import Recording, SelectionError, snapshot
from query_telemetry import MODES, TOPICS, answer_query, load_llm

BASE = Path(__file__).resolve().parent
UI = BASE.parent / "VehicleGPTInterface"


def create_app(source=None):
    app = Flask(__name__, static_folder=None)
    app.config.update(MAX_CONTENT_LENGTH=4096, TRUSTED_HOSTS=["localhost", "127.0.0.1"])
    source = source if source is not None else Recording()

    @app.get("/")
    def dashboard():
        return send_file(UI / "index.html")

    @app.get("/windshield.js")
    def windshield():
        return send_file(UI / "windshield.js")

    @app.after_request
    def disable_cache(response):
        if request.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    def select(data):
        if "vehicle_id" in data and type(data["vehicle_id"]) not in (str, int):
            raise SelectionError("Unknown vehicle")
        return source.select(data.get("vehicle_id"), data.get("date"))

    @app.errorhandler(SelectionError)
    def not_found(error):
        return jsonify(error=str(error)), 404

    @app.get("/api/telemetry")
    def telemetry():
        try:
            rows, meta = select(request.args)
        except SelectionError:
            raise
        except (OSError,ValueError):
            return jsonify(error="Recording temporarily unavailable"), 503
        return jsonify(snapshot(rows, meta))

    @app.post("/api/query")
    def query():
        data = request.get_json(silent=True)
        if not isinstance(data,dict) or not isinstance(data.get("query"),str):
            return jsonify(error="Expected a question"), 400
        question = data["query"].strip()
        if not 1 <= len(question) <= 300:
            return jsonify(error="Enter 1 to 300 characters"), 400
        topic, mode = data.get("topic","Auto"), data.get("mode","Auto")
        if topic not in ["Auto",*TOPICS] or mode not in ["Auto",*MODES]:
            return jsonify(error="Invalid analysis selection"), 400
        try:
            rows, meta = select(data)
        except SelectionError:
            raise
        except (OSError,ValueError):
            return jsonify(error="Recording temporarily unavailable"), 503
        try:
            return jsonify(answer_query(rows,meta,question,topic,mode))
        except (RuntimeError,OSError,ValueError,ImportError):
            return jsonify(error="Local inference unavailable. Check the model path and CPU build."), 503

    return app


app = create_app()
if __name__ == "__main__":
    load_llm()
    app.run(host="127.0.0.1", port=int(os.getenv("VEHICLEGPT_PORT","5000")), debug=False)

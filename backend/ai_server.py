from flask import Flask, jsonify, request
from .ai_engine import match

app = Flask(__name__)


@app.post("/match")
def match_endpoint():
    data = request.get_json(silent=True) or {}
    try:
        return jsonify(match(data.get("cv_text") or "", data.get("jobs") or []))
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400


@app.get("/health")
def health():
    return jsonify({"status": "ok"})


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=8890)

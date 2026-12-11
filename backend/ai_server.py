from flask import Flask, jsonify, request
from .ai_engine import match, semantic_similarities

app = Flask(__name__)
app.config['MAX_CONTENT_LENGTH']=2_000_000


@app.post('/similarities')
def similarities_endpoint():
    data=request.get_json(silent=True) or {}
    if not isinstance(data,dict) or not isinstance(data.get('cv_text'),str) or not isinstance(data.get('jobs'),list):
        return jsonify(error='Sai định dạng dữ liệu CV'),400
    jobs=data['jobs']
    if not data['cv_text'].strip() or len(jobs)>40 or not all(isinstance(j,dict) for j in jobs):
        return jsonify(error='Tối đa 40 tin ứng viên mỗi lượt'),400
    try:
        scores=semantic_similarities(data['cv_text'],jobs)
        return jsonify(engine='local_embedding',scores=[{'id':key,'similarity':value} for key,value in scores.items()])
    except Exception:
        return jsonify(error='Mô hình nội bộ chưa sẵn sàng'),503


@app.post("/match")
def match_endpoint():
    data = request.get_json(silent=True) or {}
    if not isinstance(data,dict) or not isinstance(data.get('jobs',[]),list) or not all(isinstance(j,dict) for j in data.get('jobs',[])):
        return jsonify(error='Sai định dạng dữ liệu CV'),400
    try:
        return jsonify(match(data.get("cv_text") or "", data.get("jobs") or []))
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400


@app.get("/health")
def health():
    return jsonify({"status": "ok"})


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=8890)

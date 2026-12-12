"""Separate lightweight local chat API; embedding/CV inference keeps its own worker."""
import hmac
import os
import threading

import requests
from flask import Flask, jsonify, request

from .career_intents import interpret
from .career_llm import local_plan

app = Flask(__name__)
app.config['MAX_CONTENT_LENGTH'] = 8192
_slot = threading.BoundedSemaphore(1)


@app.before_request
def authorize():
    secret = os.getenv('CHATBOT_API_KEY', '')
    if len(secret) < 24 or secret.upper().startswith(('CHANGE_ME','REPLACE_')):
        return jsonify(error='Chatbot chưa cấu hình'), 503
    if not hmac.compare_digest(request.headers.get('Authorization', '').encode('utf-8'), ('Bearer ' + secret).encode('utf-8')):
        return jsonify(error='Không có quyền truy cập'), 401


@app.post('/interpret')
def chat():
    data = request.get_json(silent=True)
    if not isinstance(data, dict) or not isinstance(data.get('message'), str) or not 0 < len(data['message'].strip()) <= 500:
        return jsonify(error='Câu hỏi tối đa 500 ký tự'), 422
    message = data['message'].strip()
    if interpret(message)['blocked']:
        return jsonify(intent='out_of_scope', model='scope_guard')
    if not _slot.acquire(blocking=False):
        return jsonify(error='Chatbot đang xử lý câu hỏi khác'), 503
    try:
        return jsonify(local_plan(message, data.get('context')))
    except (requests.RequestException, ValueError, KeyError, TypeError):
        # Do not log prompts, tokens or raw provider responses.
        return jsonify(error='Model hội thoại chưa sẵn sàng'), 503
    finally:
        _slot.release()


@app.get('/health')
def health():
    # A successful inference through /interpret is the acceptance check for the model.
    return jsonify(status='ok', model=os.getenv('CHATBOT_MODEL', 'qwen3:1.7b'), inference_verified=False)

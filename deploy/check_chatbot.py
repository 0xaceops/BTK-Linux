"""Run inside the chatbot container; tests real inference without exposing credentials."""
import json
import os
import sys
import time
from pathlib import Path

import requests


def main():
    headers={'Authorization': 'Bearer '+os.environ.get('CHATBOT_API_KEY','')}
    started=time.monotonic()
    try:
        if '--warmup' in sys.argv[1:]:
            sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
            from backend.career_llm import local_plan
            data=local_plan('Tìm việc kế toán ở Hà Nội',warmup=True)
        else:
            with requests.Session() as client:
                client.trust_env=False
                response=client.post('http://127.0.0.1:8891/interpret', headers=headers,
                                     json={'message':'Tìm việc kế toán ở Hà Nội'}, timeout=(2,25))
                response.raise_for_status()
                data=response.json()
        ok=(data.get('intent')=='jobs' and data.get('model')==os.getenv('CHATBOT_MODEL','qwen3:1.7b')
            and data.get('industries')==['finance'] and data.get('location')=='Hà Nội')
        print(json.dumps({'inference_ok':ok,'model':data.get('model'),
                          'seconds':round(time.monotonic()-started,2)},ensure_ascii=False))
        return 0 if ok else 1
    except (requests.RequestException,ValueError,KeyError,TypeError):
        print('Inference check failed. Check model download, CPU/RAM and chatbot logs; no credentials printed.')
        return 1


if __name__=='__main__':
    sys.exit(main())

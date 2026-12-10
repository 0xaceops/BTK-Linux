"""Read Telegram identity and webhook state without consuming updates or sending messages."""
import json
import sys
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from backend.monitor_bot import load_json, telegram_request


def main():
    settings=load_json(ROOT/'runtime/telegram-monitor.json')
    result={'configured':bool(settings.get('bot_token') and settings.get('chat_id'))}
    if result['configured']:
        identity=telegram_request(settings,'getMe')
        result.update(token_valid=bool(identity.get('ok')),bot_username=identity.get('result',{}).get('username'),
                      error_code=identity.get('error_code'))
        webhook=telegram_request(settings,'getWebhookInfo')
        result['webhook_active']=bool(webhook.get('result',{}).get('url'))
        result['webhook_check_ok']=bool(webhook.get('ok'))
    state=load_json(ROOT/'runtime/telegram-bot-state.json')
    result.update({k:state.get(k) for k in ('poll_status','last_poll_at','poll_error_code','last_response')})
    print(json.dumps(result,ensure_ascii=False,indent=2))


if __name__=='__main__':main()

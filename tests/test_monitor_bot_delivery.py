"""No real Telegram calls: reproduce a full disk after a successful reply."""
import errno
from unittest.mock import patch

import pytest

from backend.monitor_bot import MonitorBot, load_json, save_json


def make_bot(tmp_path, replies):
    paths = [tmp_path / name for name in ('settings', 'state', 'channel', 'snapshot')]
    save_json(paths[0], {'chat_id': 11, 'bot_token': 'fixture-only'})

    def telegram(method, payload):
        replies.append((method, payload))
        return {'ok': True, 'result': True}

    return MonitorBot(*paths, lambda: {}, lambda: '', call=telegram)


def start(update_id):
    return {'update_id': update_id, 'message': {'from': {'id': 11},
            'chat': {'id': 11, 'type': 'private'}, 'text': '/start'}}


@pytest.mark.parametrize('error_code', [errno.ENOSPC, errno.EACCES])
def test_unwritable_checkpoint_sends_nothing_and_preserves_pending_update(tmp_path, error_code):
    replies = []
    bot = make_bot(tmp_path, replies)
    with patch('backend.monitor_bot.save_json', side_effect=OSError(error_code, 'fixture')):
        with pytest.raises(OSError):
            bot.process_updates([start(50)])
    assert not replies and 'offset' not in bot.state
    bot.process_updates([start(50)])
    assert len(replies) == 1 and load_json(bot.state_path)['offset'] == 51


def test_disk_full_after_reply_does_not_repeat_reply_even_after_restart(tmp_path):
    replies = []
    bot = make_bot(tmp_path, replies)
    writes = 0

    def disk_fills(path, data):
        nonlocal writes
        writes += 1
        if writes > 1:
            raise OSError(errno.ENOSPC, 'fixture')
        save_json(path, data)

    with patch('backend.monitor_bot.save_json', side_effect=disk_fills):
        with pytest.raises(OSError):
            bot.process_updates([start(50)])
        bot.process_updates([start(50)])
    assert len(replies) == 1 and load_json(bot.state_path)['offset'] == 51
    restarted = make_bot(tmp_path, replies)
    restarted.process_updates([start(50), start(51)])
    assert len(replies) == 2 and load_json(bot.state_path)['offset'] == 52


def test_duplicate_batch_entries_and_old_updates_are_not_answered_twice(tmp_path):
    replies = []
    bot = make_bot(tmp_path, replies)
    bot.process_updates([start(50), start(50), start(49), start(51)])
    assert len(replies) == 2
    assert load_json(bot.state_path)['offset'] == 52


def test_handler_failure_does_not_block_later_commands(tmp_path):
    replies = []
    bot = make_bot(tmp_path, replies)
    with patch.object(bot, 'handle', side_effect=RuntimeError('fixture')):
        with pytest.raises(RuntimeError):
            bot.process_updates([start(50), start(51)])
    bot.process_updates([start(50), start(51)])
    assert len(replies) == 1 and load_json(bot.state_path)['offset'] == 52

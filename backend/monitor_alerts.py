"""Small, persisted alert state machine: sustained faults, cooldown, recovery."""
class AlertTracker:
    def __init__(self, records=None, consecutive=3, cooldown=1800, sustain_seconds=None, max_gap=None):
        self.records = records or {}
        self.consecutive = consecutive
        self.cooldown = cooldown
        self.sustain_seconds = sustain_seconds or {}
        self.severity = {}
        self.max_gap = max_gap

    def evaluate(self, conditions, now):
        events = []
        for key, message in conditions.items():
            record = self.records.setdefault(key, {'count': 0, 'active': False, 'last_sent': None})
            level=self.severity.get(key,'critical')
            if self.max_gap is not None and (record.get('last_observed') is None or not 0<=now-record['last_observed']<=self.max_gap):
                record['count']=0
            record['last_observed']=now
            if message:
                if not record.get('count') or record.get('candidate_level')!=level:
                    record['first_seen'] = now
                    record['count']=0
                record['candidate_level']=level
                record['count'] += 1
                sustained = now - record.get('first_seen', now) >= self.sustain_seconds.get(key, 0)
                repeat_due = self.cooldown is not None and (record['last_sent'] is None or now - record['last_sent'] >= self.cooldown)
                ranks={'warning':1,'critical':2}
                escalated=ranks.get(level,2)>ranks.get(record.get('last_level','critical'),2)
                if record['count'] >= self.consecutive and sustained and (not record['active'] or escalated or repeat_due):
                    events.append({'key': key, 'recovery': False, 'message': message,'severity':level})
            else:
                record['count'] = 0
                if record['active']:
                    events.append({'key': key, 'recovery': True, 'message': f'{key}: đã trở lại bình thường.'})
        return events

    def acknowledge(self, events, now):
        # Only acknowledge after delivery succeeds, so failed sends can retry.
        for event in events:
            record = self.records[event['key']]
            record['active'] = not event['recovery']
            record['last_sent'] = now
            if not event['recovery']:
                record['last_level']=event.get('severity','critical')

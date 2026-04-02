import json
import os

message_log_file = r'd:\Coursera\email-sender\email-sender\message_log.json'
warmup_state_file = r'd:\Coursera\email-sender\email-sender\warmup_state.json'
target_date = '2026-03-28'

# 1. Update message_log.json
if os.path.exists(message_log_file):
    with open(message_log_file, 'r') as f:
        log_data = json.load(f)
    
    for sender in log_data:
        for entry in log_data[sender]:
            # entry['sent_at'] format: '2026-04-01 HH:MM:SS'
            if ' ' in entry['sent_at']:
                time_part = entry['sent_at'].split(' ')[1]
                entry['sent_at'] = f"{target_date} {time_part}"
            else:
                entry['sent_at'] = target_date
    
    with open(message_log_file, 'w') as f:
        json.dump(log_data, f, indent=2)
    print("Updated message_log.json")

# 2. Update warmup_state.json
if os.path.exists(warmup_state_file):
    with open(warmup_state_file, 'r') as f:
        state_data = json.load(f)
    
    # Update warmup_start_date
    state_data['warmup_start_date'] = target_date
    
    # helper to replace keys
    def replace_keys(d, old_key, new_key):
        if old_key in d:
            d[new_key] = d.pop(old_key)

    # We want to replace ANY date key with the target_date
    # Find all current date keys
    date_keys = set()
    if 'daily_counts' in state_data:
        for sender in state_data['daily_counts']:
            date_keys.update(state_data['daily_counts'][sender].keys())
    if 'sent_pairs_today' in state_data:
        date_keys.update(state_data['sent_pairs_today'].keys())
    if 'domain_daily_counts' in state_data:
        for domain in state_data['domain_daily_counts']:
            date_keys.update(state_data['domain_daily_counts'][domain].keys())
    if 'batch_counts' in state_data:
        for sender in state_data['batch_counts']:
            date_keys.update(state_data['batch_counts'][sender].keys())

    for old_date in date_keys:
        if old_date == target_date: continue
        
        if 'daily_counts' in state_data:
            for sender in state_data['daily_counts']:
                if old_date in state_data['daily_counts'][sender]:
                    val = state_data['daily_counts'][sender].pop(old_date)
                    state_data['daily_counts'][sender][target_date] = state_data['daily_counts'][sender].get(target_date, 0) + val
        
        if 'sent_pairs_today' in state_data:
            if old_date in state_data['sent_pairs_today']:
                val = state_data['sent_pairs_today'].pop(old_date)
                state_data['sent_pairs_today'][target_date] = state_data['sent_pairs_today'].get(target_date, []) + val
        
        if 'domain_daily_counts' in state_data:
            for domain in state_data['domain_daily_counts']:
                if old_date in state_data['domain_daily_counts'][domain]:
                    val = state_data['domain_daily_counts'][domain].pop(old_date)
                    state_data['domain_daily_counts'][domain][target_date] = state_data['domain_daily_counts'][domain].get(target_date, 0) + val
                    
        if 'batch_counts' in state_data:
            for sender in state_data['batch_counts']:
                if old_date in state_data['batch_counts'][sender]:
                    val = state_data['batch_counts'][sender].pop(old_date)
                    state_data['batch_counts'][sender][target_date] = state_data['batch_counts'][sender].get(target_date, 0) + val

    # Update receiver_history
    if 'receiver_history' in state_data:
        for recv in state_data['receiver_history']:
            for entry in state_data['receiver_history'][recv]:
                entry['date'] = target_date
                if 'time' in entry and ' ' in entry['time']:
                    time_part = entry['time'].split(' ')[1]
                    entry['time'] = f"{target_date} {time_part}"
    
    with open(warmup_state_file, 'w') as f:
        json.dump(state_data, f, indent=2)
    print("Updated warmup_state.json")

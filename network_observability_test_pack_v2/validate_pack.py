#!/usr/bin/env python3
"""Kontroluje integritu balicku bez znalosti agenta."""
import csv,json
from datetime import datetime,timedelta
from pathlib import Path
P=Path(__file__).resolve().parent
man=json.loads((P/'scenario_manifest.json').read_text(encoding='utf8'))
truth=json.loads((P/'expected_results.json').read_text(encoding='utf8'))
top=json.loads((P/'topology.json').read_text(encoding='utf8'))
assert len(man['scenarios'])==len(truth['scenarios'])==7
ids=[s['scenario_id'] for s in man['scenarios']]
assert ids==[x['scenario_id'] for x in truth['scenarios']]
devices={d['id'] for d in top['devices']}
links={l['id'] for l in top['links']}
assert devices==set(man['devices'])
for meta,expected in zip(man['scenarios'],truth['scenarios']):
    with (P/meta['file']).open(newline='',encoding='utf8') as fh:
        data=list(csv.DictReader(fh))
    assert len(data)==180,(meta,len(data))
    assert set(data[0])==set(man['input_schema'])
    from collections import Counter
    assert dict(Counter(r['device'] for r in data))=={d:60 for d in devices}
    for r in data:
        assert r['device'] in devices
        assert r['timestamp']>=man['time_start'] and r['timestamp']<=man['time_end']
    assert expected['expected']['observed_device'] in devices or expected['expected']['observed_device'] is None
    assert expected['expected']['suspected_link_id'] in links or expected['expected']['suspected_link_id'] is None
    assert expected['expected']['problem_type'] in truth['problem_type_enum']
    assert set(expected['expected']['acceptable_actions']).issubset(truth['action_enum'])
    print('OK',meta['scenario_id'],len(data),'radku')
# Explicitni kontrola vztahu scenare 06, bez odvozovani presne prahove hodnoty z textu.
six=[s for s in truth['scenarios'] if s['scenario_id']=='06'][0]
assert six['expected']['observed_device']=='core-r1'
assert six['expected']['suspected_link_id']=='link-core-access'
assert six['early_warning']['latest_warning_timestamp']=='2026-11-09T10:35:00'
assert six['early_warning']['first_significant_packet_loss_timestamp']>six['early_warning']['latest_warning_timestamp']
print('OK: 7 scenaru, topologie, strukturovany oracle a deadline scenare 06')

#!/usr/bin/env python3
"""Jednoduchý automatický hodnoticí skript; standardní knihovna Pythonu.
Použití: python score_predictions.py agent_predictions.json
Vyhodnocení odpovídá přesnému pojmenování tříd/zařízení a přijetí alespoň jedné vhodné akce.
"""
import json,sys
from pathlib import Path
from datetime import datetime

ROOT=Path(__file__).resolve().parent

def dt(v):
    try: return datetime.fromisoformat(v)
    except (ValueError,TypeError): return None

def score(predictions, oracle):
    ids={s['scenario_id'] for s in oracle['scenarios']}
    by_id={}
    errors=[]
    for p in predictions:
        sid=p.get('scenario_id')
        if sid not in ids:
            errors.append(f'Neznamy scenar: {sid!r}')
        if sid in by_id:
            errors.append(f'Duplicitni scenar: {sid!r}')
        by_id[sid]=p
    report=[]; earned=0; possible=0
    for s in oracle['scenarios']:
        sid=s['scenario_id']; exp=s['expected']; p=by_id.get(sid,{})
        tests={
           'problem_type':p.get('problem_type')==exp['problem_type'],
           'observed_device':p.get('observed_device','__missing__')==exp['observed_device'],
        }
        actions=p.get('recommended_actions')
        if not isinstance(actions,list):actions=[]
        if exp['problem_type']=='normal':
            tests['recommended_actions']=len(actions)==0
        else:
            tests['recommended_actions']=bool(set(actions)&set(exp['acceptable_actions']))
        # Lokalizace konkretniho spoje se hodnoti jen tam, kde je uvedena v oracle.
        if exp['suspected_link_id'] is not None:
            tests['suspected_link_id']=p.get('suspected_link_id')==exp['suspected_link_id']
        if s.get('early_warning',{}).get('required'):
            e=s['early_warning']; dec=dt(p.get('decision_timestamp'))
            seen=dt(p.get('observed_until'))
            start=dt(s['event_window']['start']); deadline=dt(e['latest_warning_timestamp'])
            # Kontrolujeme deklarovany cas rozhodnuti a maximalni cas zpracovanych dat.
            # Realny causal replay vyzaduje pri behu agenta predat pouze zkraceny CSV vstup.
            tests['early_warning_on_time']=bool(dec and seen and start and deadline and start<=dec<=seen<=deadline)
        good=sum(tests.values()); total=len(tests)
        earned+=good;possible+=total
        report.append({'scenario_id':sid,'passed':good,'total':total,'checks':tests})
    return {'score':earned,'max_score':possible,'scenarios':report,'errors':errors}

def main():
    if len(sys.argv)!=2:
        print('Pouziti: python score_predictions.py agent_predictions.json');return 2
    try:
        oracle=json.loads((ROOT/'expected_results.json').read_text(encoding='utf8'))
        obj=json.loads(Path(sys.argv[1]).read_text(encoding='utf8'))
        predictions=obj['predictions']
        if not isinstance(predictions,list):raise ValueError('predictions musi byt pole')
        result=score(predictions,oracle)
    except (OSError,ValueError,KeyError,TypeError) as exc:
        print('Chyba:',exc);return 2
    for r in result['scenarios']:
        checks='; '.join(f'{k}={"OK" if v else "FAIL"}' for k,v in r['checks'].items())
        print(f"{r['scenario_id']}: {r['passed']}/{r['total']} | {checks}")
    print(f"CELKEM: {result['score']}/{result['max_score']}")
    if result['errors']:
        for e in result['errors']:print('CHYBA:',e)
    return 1 if result['errors'] or result['score']!=result['max_score'] else 0

if __name__=='__main__':sys.exit(main())

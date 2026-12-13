#!/usr/bin/env python3
"""Sestavi kauzalni prefix scenare pro early-warning test.
Priklad: python slice_metrics.py metrics/scenario_06.csv 2026-11-09T10:35:00 scenario_06_prefix.csv
"""
import csv,sys
from pathlib import Path
from datetime import datetime

def main():
    if len(sys.argv)!=4:
        print('Pouziti: python slice_metrics.py <vstup.csv> <YYYY-MM-DDTHH:MM:SS> <vystup.csv>');return 2
    src,cutoff,dst=sys.argv[1:]
    limit=datetime.fromisoformat(cutoff)
    if Path(src).resolve()==Path(dst).resolve():raise ValueError('Vystup nesmi prepsat vstup')
    with open(src,newline='',encoding='utf8') as f:
        reader=csv.DictReader(f); fields=reader.fieldnames
        rows=[r for r in reader if datetime.fromisoformat(r['timestamp'])<=limit]
    with open(dst,'w',newline='',encoding='utf8') as f:
        writer=csv.DictWriter(f,fieldnames=fields);writer.writeheader();writer.writerows(rows)
    print(f'Zapsano {len(rows)} radku do {dst}')
    return 0
if __name__=='__main__':sys.exit(main())

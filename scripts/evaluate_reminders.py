#!/usr/bin/env python3
"""Export spoiler-bounded reminders for human review, then score completed judgements. No model or network."""
import argparse
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))
from database import CharacterDB
import recall
import spoiler

FIELDS=('factually_correct','correct_character','correct_episode','spoiler_safe')


def export(db,show_id,season,episode):
    rows=[]
    show_name=(db.get_show(show_id) or {}).get('show_name',show_id)
    sources={(r['season'],r['episode']):r for r in db.get_episode_sources(show_id)}
    for char in db.get_show_characters(show_id):
        arc,_=spoiler.pick_arc(db,char['character_id'],season,episode,None)
        if not spoiler.is_met(char,season,episode,arc,None): continue
        notes=recall.for_character(db,char,season,episode)
        evidence=[('previously',r,None) for r in notes['previously']]
        evidence += [('connection',r['context'],{'character_id':r['character_id'],'name':r['name']}) for r in notes['connections']]
        seen=set()
        for kind,item,related in evidence:
            key=(item['source_sha256'],related['character_id'] if related else None)
            if key in seen: continue
            seen.add(key)
            source=sources[(item['season'],item['episode'])]
            rows.append({'show_id':show_id,'show_name':show_name,'kind':kind,'related_character':related,
                         'character_id':char['character_id'],'character_name':char['character_name'],
                         'viewing_position':{'season':season,'episode':episode},'evidence':item,
                         'source_overview':source['overview'],'labels':{f:None for f in FIELDS}})
    return rows


def score(rows):
    reviewed=[r for r in rows if all(type(r.get('labels',{}).get(f)) is bool for f in FIELDS)]
    return {'exported':len(rows),'reviewed':len(reviewed),'pending':len(rows)-len(reviewed),
            'human_checks':{f:{'correct':sum(r['labels'][f] for r in reviewed),'total':len(reviewed)} for f in FIELDS},
            'evidence_failures':sum(r['evidence']['quote'] != r['source_overview'][r['evidence']['quote_start']:r['evidence']['quote_end']]
                 or recall.digest(r['source_overview']) != r['evidence']['source_sha256'] for r in rows),
            'limits':'Manual judgements on selected examples, not a benchmark or measured accuracy for all shows.'}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('stage',choices=['export','score'])
    p.add_argument('--db',type=Path,default=ROOT/'data/goldfish-brain.db')
    p.add_argument('--show');p.add_argument('--season',type=int);p.add_argument('--episode',type=int)
    p.add_argument('--labels',type=Path);p.add_argument('--out',required=True,type=Path)
    args=p.parse_args()
    if args.stage=='export':
        if not args.show or not args.season or not args.episode or min(args.season,args.episode)<1:
            p.error('Export requires --show, --season and --episode')
        db=CharacterDB(args.db,readonly=True)
        try:result=export(db,args.show,args.season,args.episode)
        finally:db.close()
    else:
        if not args.labels:p.error('Score requires --labels')
        result=score(json.loads(args.labels.read_text()))
    args.out.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
    with args.out.open('x') as stream:json.dump(result,stream,indent=2)
    args.out.chmod(0o600)
    print(f'Wrote {args.out}. No external calls were made.')


if __name__=='__main__':main()

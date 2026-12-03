#!/usr/bin/env python3
"""Collect numbered, completed-episode recaps for roles. Preview unless --apply."""
import argparse
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))
import config_store
from database import CharacterDB
import role_sources


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--show')
    parser.add_argument('--apply',action='store_true')
    parser.add_argument('--db',type=Path,default=ROOT/'data/goldfish-brain.db')
    parser.add_argument('--config',type=Path,default=ROOT/'data/config.json')
    args=parser.parse_args()
    cfg=config_store.read_config(args.config)
    db=CharacterDB(args.db,readonly=not args.apply)
    total=0
    try:
        for show in db.get_ready_shows():
            sid=show['show_id']
            if args.show and sid!=args.show:continue
            pos=cfg if cfg.get('show_id')==sid else config_store.positions(cfg).get(sid,{})
            s,e=pos.get('season',1),pos.get('episode',1)
            if type(s) is not int or type(e) is not int or min(s,e)<1 or (s,e)==(1,1):continue
            for title in role_sources.PAGES.get(sid,[]):
                html,canonical,revision=role_sources.fetch_page(title)
                rows=role_sources.parse_episode_rows(html,canonical,revision,sid,(s,e))
                if args.apply:db.store_role_sources(sid,rows,page_url=role_sources.page_url(canonical))
                total+=len(rows)
                print(json.dumps({'show':sid,'page':canonical,'completed_episode_recaps':len(rows),'stored':args.apply}),flush=True)
        print(json.dumps({'episode_recaps':total,'stored':args.apply}))
    except Exception:
        parser.exit(1,'Could not read a recap safely; existing biographies and notes were left unchanged.\n')
    finally:db.close()


if __name__=='__main__':main()

#!/usr/bin/env python3
"""Refresh local episode evidence. Preview by default; --apply stores sources, never edits notes."""
import argparse
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))
from database import CharacterDB
import episode_sources
import keystore


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--show',required=True)
    parser.add_argument('--apply',action='store_true')
    parser.add_argument('--db',type=Path,default=ROOT/'data/goldfish-brain.db')
    args=parser.parse_args()
    db=CharacterDB(args.db,readonly=True)
    show=db.get_show(args.show)
    db.close()
    if not show or not show.get('tmdb_id'): parser.error('Show is missing a TMDB id')
    key=keystore.get_key('TMDB_API_KEY',ROOT/'.env')
    if not key: parser.error('Add a TMDB key in Settings first')
    try:
        guide=episode_sources.fetch_guide(show['tmdb_id'],key)
        if not guide: raise ValueError('No episode sources returned')
        if args.apply:
            db=CharacterDB(args.db)
            try: db.store_episode_sources(args.show,guide)
            finally: db.close()
        print(f'{"Stored" if args.apply else "Preview:"} {len(guide)} episode sources. No biographies or user notes changed.')
    except Exception:
        # Provider exceptions can contain credential-bearing URLs.
        parser.exit(1,'Could not refresh episode sources. Existing notes and sources were kept.\n')


if __name__=='__main__': main()

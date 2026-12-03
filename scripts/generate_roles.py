#!/usr/bin/env python3
"""Generate sourced roles for watched positions. Preview is local; --apply uses Claude credit."""
import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'src'))
import config_store
from database import CharacterDB
import keystore
import spoiler
import story_roles


def generate(db, cfg, client, show_id=None, refresh_ai=False, refresh_legacy=False, quote_first=False):
    counts = {'characters_considered':0, 'saved':0, 'unsupported':0, 'kept_existing':0, 'errors':0}
    for show in db.get_ready_shows():
        sid = show['show_id']
        if show_id and show_id != sid: continue
        position = config_store.positions(cfg).get(sid, {})
        if cfg.get('show_id') == sid: position = cfg
        season, episode = position.get('season', 1), position.get('episode', 1)
        if type(season) is not int or type(episode) is not int or min(season, episode) < 1: continue
        for char in db.get_show_characters(sid):
            arc, _ = spoiler.pick_arc(db, char['character_id'], season, episode, None)
            if not spoiler.is_met(char, season, episode, arc, None): continue
            counts['characters_considered'] += 1
            # Includes deliberate empty versions: never replace a person's decision.
            existing = db.get_story_role_before(char['character_id'], season, episode)
            try:
                legacy = existing and isinstance(json.loads(existing['evidence_json']),list)
            except (ValueError,TypeError):
                legacy = False
            usable = existing and story_roles.for_character(db,char,season,episode)
            if db.has_user_story_role(char['character_id']) or (usable and not refresh_ai and not (refresh_legacy and legacy)):
                counts['kept_existing'] += 1; continue
            try:
                draft = (story_roles.draft_from_summaries(db, char, season, episode, client,quote_first=True)
                         if quote_first else story_roles.draft_from_summaries(db, char, season, episode, client))
                if story_roles.save_generated(db, char, draft, season, episode): counts['saved'] += 1
                else: counts['unsupported'] += 1
            except Exception:
                counts['errors'] += 1
                # Stop after a provider failure, rather than repeat failing paid requests.
                return counts
    return counts


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--show')
    parser.add_argument('--apply', action='store_true')
    parser.add_argument('--refresh-ai', action='store_true', help='Refresh generated roles; always preserve user versions')
    parser.add_argument('--refresh-legacy', action='store_true', help='Replace old extracted roles while keeping current summaries')
    parser.add_argument('--from-quotes', action='store_true', help='Select an explicit source sentence before writing the role')
    parser.add_argument('--db', type=Path, default=ROOT/'data/goldfish-brain.db')
    parser.add_argument('--config', type=Path, default=ROOT/'data/config.json')
    args = parser.parse_args()
    if not args.apply:
        print('Preview only. --apply uses Claude API credit to fill supported, missing roles at saved viewing positions. No biographies or arc notes change.')
        return
    cfg = config_store.read_config(args.config)
    key = keystore.get_key('ANTHROPIC_API_KEY', ROOT/'.env', config_path=args.config)
    if not key: parser.exit(1, 'Add a Claude API key in Settings first.\n')
    import anthropic
    db = CharacterDB(args.db)
    try:
        with anthropic.Anthropic(api_key=key, timeout=30, max_retries=0) as client:
            counts = generate(db, cfg, client, args.show, refresh_ai=args.refresh_ai,
                              refresh_legacy=args.refresh_legacy,quote_first=args.from_quotes)
        print(json.dumps(counts))
        if counts['errors']: parser.exit(1, 'Generation stopped after an error; existing notes and saved roles were kept.\n')
    finally:
        db.close()


if __name__ == '__main__': main()

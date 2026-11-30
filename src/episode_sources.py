"""Download episode overviews from TMDB. No LLM calls and no screenshot access."""
import json
import time
import urllib.parse
import urllib.request


def fetch_guide(tmdb_id, api_key, get=None):
    def default_get(path):
        url='https://api.themoviedb.org/3'+path+'?'+urllib.parse.urlencode({'api_key':api_key})
        with urllib.request.urlopen(urllib.request.Request(url,headers={'User-Agent':'GoldfishBrain/1.0'}),timeout=8) as response:
            return json.load(response)
    get=get or default_get
    show=get(f'/tv/{tmdb_id}')
    rows=[]
    for season in show.get('seasons',[]):
        sn=season.get('season_number',0)
        if sn<1: continue
        for ep in get(f'/tv/{tmdb_id}/season/{sn}').get('episodes',[]):
            rows.append({'season':sn,'episode':ep['episode_number'],'overview':ep.get('overview') or ''})
        time.sleep(.25)
    return rows

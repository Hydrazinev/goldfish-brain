"""Import only explicitly numbered Wikipedia episode recap rows, never cast biographies.

Sources stay separate from TMDB recall. Future/current rows, combined episodes and
unrecognised table layouts abstain; season-wide Plot sections are never imported.
"""
import re
from urllib.parse import quote, urlsplit

import requests
from bs4 import BeautifulSoup

import recall


PAGES = {
    'altered-carbon': ['Altered Carbon (TV series)'],
    'better-call-saul': ['Better Call Saul season %d' % n for n in range(1, 7)],
    'breaking-bad': ['Breaking Bad season 1','Breaking Bad season 2'],
    'dark': ['Dark (TV series)'],
    'dhindora': ['Dhindora'],
    'from': ['List of From episodes'],
    'friends': ['Friends season 1'],
    'ozark': ['Ozark (TV series)'],
    'peaky-blinders': ['List of Peaky Blinders episodes'],
    'the-sandman': ['The Sandman (TV series)'],
}


def source_id(show_id, season, episode, url):
    return 'wiki:' + recall.digest(f'{show_id}:{season}:{episode}:{url}')


def page_url(title):
    return 'https://en.wikipedia.org/wiki/' + quote(title.replace(' ','_'),safe='()_')


def valid_url(url):
    try:
        p = urlsplit(url)
        return (p.scheme == 'https' and p.netloc == 'en.wikipedia.org' and p.path.startswith('/wiki/')
                and not p.query and re.fullmatch(r'ep\d+',p.fragment) is not None)
    except (ValueError,TypeError): return False


def parse_episode_rows(html, title, revision, show_id, before):
    if type(revision) is not int or revision < 1: return []
    soup = BeautifulSoup(html, 'html.parser')
    result = {}
    for table in soup.select('table.wikiepisodetable'):
        header = table.find('tr')
        cells = header.find_all(['th','td'], recursive=False) if header else []
        if len(cells) < 3 or not re.search(r'\bin\s+(?:season|series)\b',cells[1].get_text(' ',strip=True),re.I):
            continue
        heading = table.find_previous(['h2','h3','h4'])
        label = heading.get_text(' ',strip=True) if heading else ''
        match = re.match(r'^(?:Season|Series)\s+(\d+)\b',label,re.I)
        if not match:
            # A dedicated season article has an explicit season in its title.
            match = re.search(r'\bseason\s+(\d+)$',title,re.I) if label.startswith('Episodes') else None
        if not match: continue
        season = int(match[1])
        if season < 1: continue
        for row in table.select('tr.vevent'):
            cells = row.find_all(['th','td'], recursive=False)
            if len(cells) < 3 or any(c.get('rowspan','1') != '1' for c in cells[:2]): continue
            overall, episode = [c.get_text(' ',strip=True) for c in cells[:2]]
            if not overall.isdigit() or not episode.isdigit(): continue
            episode = int(episode)
            if episode < 1 or (season,episode) >= before: continue
            following = row.find_next_sibling('tr')
            if following is None or 'vevent' in following.get('class',[]): continue
            descriptions = following.select('td.description')
            if len(descriptions) != 1: continue
            description = descriptions[0]
            if (description.get('rowspan','1') != '1' or description.find_parent('tr') is not following
                    or description.find('table') is not None
                    or len(following.find_all(['td','th'],recursive=False)) != 1): continue
            for extra in description.select('sup,script,style,.reference,.mw-editsection,.hatnote'): extra.decompose()
            text = description.get_text(' ',strip=True)
            if not text or len(text) > 16000: continue
            url = page_url(title) + '#ep' + overall
            key = (season,episode)
            if key in result: raise ValueError('Ambiguous episode numbering')
            result[key] = {'source_id':source_id(show_id,season,episode,url),'season':season,'episode':episode,
                           'source_url':url,'overview':text,'source_sha256':recall.digest(text),'revision':revision}
    return list(result.values())


def fetch_page(title, get=requests.get):
    response = get('https://en.wikipedia.org/w/api.php',params={
        'action':'parse','page':title,'prop':'text|revid','format':'json','redirects':1},
        headers={'User-Agent':'GoldfishBrain/1.0 (https://github.com/Hydrazinev/goldfish-brain; local episode context)'},
        timeout=20,allow_redirects=False)
    response.raise_for_status()
    if response.status_code != 200 or len(response.content) > 5_000_000: raise ValueError('Unexpected source response')
    page = response.json()['parse']
    normalise = lambda value: re.sub(r'[^a-z0-9]','',value.casefold())
    if normalise(page['title']) != normalise(title): raise ValueError('Unexpected article identity')
    return page['text']['*'],page['title'],page['revid']

#!/usr/bin/env python3
"""Trial matches builder. Reads the live matches-month.json (read-only) for the ESPN leagues,
adds the Egyptian Premier League from GOAL API, overlays live/final scores. Writes matches-trial.json.
Never writes an empty/partial file; keeps the last good data when a source fails."""
import json, os, sys, re, time, unicodedata, difflib, urllib.request, urllib.error, datetime as dt
from zoneinfo import ZoneInfo
CAIRO = ZoneInfo('Africa/Cairo')
BASE_URL = 'https://raw.githubusercontent.com/cibrahim258654-sys/ibrahimtv-config/main/matches-month.json'
API = 'https://api.goal-api.com/v1'
EGY_LEAGUE = 'cmr77dwd000irrx06go0ax033'
OUT = 'matches-trial.json'
DETAILS_OUT = 'details-trial.json'
KEY = os.environ.get('GOAL_API_KEY', '').strip()
HOURLY = os.environ.get('FULL_OVERLAY', '') == '1' or dt.datetime.now(dt.timezone.utc).minute < 15
state = {'remaining': None, 'calls': 0}
AR = {'Abu Qir Semad': 'أبو قير للأسمدة', 'Al Ahly': 'الأهلي', 'Al Ittihad': 'الاتحاد السكندري', 'Al Masry': 'المصري', 'Al Qanah': 'القناة',
 'Arab Contractors': 'المقاولون العرب', 'Asyut Petroleum': 'بترول أسيوط', 'Ceramica Cleopatra': 'سيراميكا كليوباترا', 'El Gaish': 'طلائع الجيش',
 'El Gouna': 'الجونة', 'Enppi': 'إنبي', 'Ghazl El Mahallah': 'غزل المحلة', 'Modern Sport': 'مودرن سبورت', 'National Bank Egypt': 'البنك الأهلي',
 'Petrojet': 'بتروجت', 'Pyramids': 'بيراميدز', 'Smouha': 'سموحة', 'Wadi Degla': 'وادي دجلة', 'ZED': 'زد', 'Zamalek': 'الزمالك'}
BIG = {'Al Ahly', 'Zamalek', 'Pyramids'}

def http(url, headers=None, timeout=40):
    req = urllib.request.Request(url, headers=headers or {})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode('utf-8'), r.headers

def goal(path):
    if not KEY: raise RuntimeError('no key')
    last = None
    for attempt in range(2):  # at most 2 tries
        try:
            body, h = http(API + path, {'Authorization': 'Bearer ' + KEY})
            state['calls'] += 1
            rem = h.get('x-ratelimit-remaining')
            if rem is not None: state['remaining'] = int(rem)
            j = json.loads(body)
            if not j.get('success'): raise RuntimeError('api error')
            return j
        except urllib.error.HTTPError as e:
            last = e
            if e.code == 429: raise
            time.sleep(2)
        except Exception as e:
            last = e; time.sleep(2)
    raise last

def goal_pages(path, maxpages):
    rows = []; off = 0
    sep = '&' if '?' in path else '?'
    for _ in range(maxpages):
        j = goal(f'{path}{sep}limit=100&offset={off}')
        rows += j['data']
        if not (j.get('pagination') or {}).get('hasMore'): break
        off += 100
    return rows

def cairo_day(iso_utc):
    return dt.datetime.fromisoformat(iso_utc.replace('Z', '+00:00')).astimezone(CAIRO).date().isoformat()

def to_int(v):
    try: return int(v)
    except Exception: return None

def norm(s):
    s = unicodedata.normalize('NFKD', s).encode('ascii', 'ignore').decode().lower().replace('&', 'and')
    s = re.sub(r'\b(fc|cf|afc|sc|ac|as|ssc|rc|cd|ca|club|de|the|fk|sv|tsg|vfb|vfl|aj|us|og|ogc|1899|04|05)\b', '', s)
    return re.sub(r'[^a-z0-9]', '', s)

def sim(a, b):
    a, b = norm(a), norm(b)
    if not a or not b: return 0
    if a in b or b in a: return 1
    return difflib.SequenceMatcher(None, a, b).ratio()

def parse(iso): return dt.datetime.fromisoformat(iso.replace('Z', '+00:00'))

def egypt_match(x):
    home, away = x['homeTeamName'], x['awayTeamName']
    pr = 70 + 25 * ((home in BIG) + (away in BIG))
    m = {'id': 'goal-' + x['id'], 'league': 'الدوري المصري', 'leagueId': 'egy.1', 'home': AR.get(home, home), 'away': AR.get(away, away),
         'kickoff': x['kickoffUtc'].replace('.000Z', 'Z')[:16] + 'Z', 'day': cairo_day(x['kickoffUtc']),
         'homeLogo': x.get('teamHomeBadge') or '', 'awayLogo': x.get('teamAwayBadge') or '', 'homeColor': 'bc263a', 'awayColor': '246760',
         'priority': pr, 'source': 'goal-api', 'homeId': x.get('homeTeamId') or '', 'awayId': x.get('awayTeamId') or ''}
    apply_live(m, x)
    if x.get('matchRound'): m['round'] = str(x['matchRound'])
    if x.get('matchStadium'): m['venue'] = x['matchStadium']
    return m

def apply_live(m, x):
    st = (x.get('matchStatus') or '').upper()
    if st in ('LIVE', 'FINISHED', 'SCHEDULED', 'POSTPONED', 'CANCELLED', 'SUSPENDED'):
        m['status'] = st
    if st in ('LIVE', 'FINISHED'):
        h, a = to_int(x.get('homeTeamScore')), to_int(x.get('awayTeamScore'))
        if h is not None and a is not None: m['homeScore'], m['awayScore'] = h, a
    if st == 'LIVE' and x.get('matchMinute'): m['minute'] = str(x['matchMinute'])


def shape_events(j):
    out = []
    for e in (j or {}).get('data', []):
        if e.get('type') != 'GOAL': continue
        side = 'h' if e.get('homeScorer') else 'a'
        out.append({'t': str(e.get('time') or ''), 's': side, 'p': e.get('homeScorer') or e.get('awayScorer') or '',
                    'a': e.get('homeAssist') or e.get('awayAssist') or '', 'sc': e.get('score') or ''})
    return out

def shape_side(side):
    side = side or {}
    def pl(r): return {'n': str(r.get('lineupNumber') or ''), 'name': r.get('lineupPlayer') or '', 'pos': r.get('playerPosition') or ''}
    return {'start': [pl(r) for r in side.get('startingLineups', [])], 'subs': [pl(r) for r in side.get('substitutes', [])],
            'coach': ((side.get('coach') or [{}])[0].get('lineupPlayer') or '')}

def shape_lineups(j):
    d = (j or {}).get('data', {})
    return {'home': shape_side(d.get('home')), 'away': shape_side(d.get('away'))}

def shape_stats(j):
    d = ((j or {}).get('data') or {}).get('match') or {}
    return [{'k': r.get('type'), 'h': r.get('home'), 'a': r.get('away')} for r in d.get('fullTime', []) if r.get('type')]

def shape_h2h(j):
    rows = ((j or {}).get('data') or {}).get('directMatches') or []
    rows = sorted(rows, key=lambda r: r.get('match_date') or '', reverse=True)[:5]
    return [{'d': r.get('match_date'), 'h': r.get('match_hometeam_name'), 'a': r.get('match_awayteam_name'),
             'hs': r.get('match_hometeam_score'), 'as': r.get('match_awayteam_score')} for r in rows]

def build_details(egy, now):
    """Details for Egyptian matches only: live / finished (last 3 days) / starting within 48h. Cached between runs."""
    try: prev = json.load(open(DETAILS_OUT, encoding='utf-8')).get('details', {})
    except Exception: prev = {}
    out = {}; calls0 = state['calls']
    def budget_ok(): return state['calls'] - calls0 < 60 and (state['remaining'] is None or state['remaining'] > 150)
    for m in sorted(egy, key=lambda m: m['kickoff']):
        gid = m['id'].replace('goal-', '', 1)
        ko = parse(m['kickoff']); delta = (ko - now).total_seconds()
        st = m.get('status')
        want = st == 'LIVE' or (st == 'FINISHED' and delta > -3 * 86400) or (st != 'FINISHED' and 0 <= delta < 48 * 3600) or (st != 'FINISHED' and -3 * 3600 < delta < 0)
        if not want:
            if gid in prev and delta > -10 * 86400: out[gid] = prev[gid]
            continue
        e = dict(prev.get(gid, {}))
        try:
            if st == 'LIVE' or (st == 'FINISHED' and not e.get('final')):
                if not budget_ok(): out[gid] = e; continue
                e['events'] = shape_events(goal(f'/fixtures/{gid}/events'))
                e['stats'] = shape_stats(goal(f'/fixtures/{gid}/statistics'))
                e['lineups'] = shape_lineups(goal(f'/fixtures/{gid}/lineups'))
                e['final'] = st == 'FINISHED'
            elif st != 'FINISHED':
                lu = e.get('lineups') or {}
                if not (lu.get('home') or {}).get('start') and budget_ok():
                    e['lineups'] = shape_lineups(goal(f'/fixtures/{gid}/lineups'))
            if not e.get('h2h') and m.get('homeId') and m.get('awayId') and budget_ok():
                e['h2h'] = shape_h2h(goal(f"/h2h/{m['homeId']}/{m['awayId']}"))
        except Exception as ex:
            print('details failed for', gid, ex)
        if e: out[gid] = e
    return out

def load_prev():
    try:
        return json.load(open(OUT, encoding='utf-8'))
    except Exception:
        return None

STATUS_OUT = 'status-trial.json'
def write_status(now, ok, problems):
    try: old = json.load(open(STATUS_OUT, encoding='utf-8'))
    except Exception: old = {}
    st = {'schema': 1, 'lastRun': now.isoformat(), 'lastOk': now.isoformat() if ok else old.get('lastOk'), 'ok': ok, 'problems': problems}
    json.dump(st, open(STATUS_OUT, 'w', encoding='utf-8'), ensure_ascii=False, separators=(',', ':'))

def main():
    prev = load_prev()
    now = dt.datetime.now(dt.timezone.utc)
    today = now.astimezone(CAIRO).date()
    sources = {}
    # 1) base (read only)
    base_ok = True
    try:
        body, _ = http(BASE_URL)
        b = json.loads(body)
        assert b.get('schema') == 1 and len(b['matches']) > 20
        others = [m for m in b['matches'] if m.get('leagueId') != 'egy.1']
        from_day, through_day = b['fromDay'], b['throughDay']
        sources['espn'] = {'status': 'ok', 'fetchedAt': now.isoformat(), 'sourceUrl': BASE_URL, 'license': 'ESPN public scoreboard (via existing config)', 'latestDay': through_day}
    except Exception as e:
        base_ok = False
        print('base failed', e)
        if not prev: sys.exit('no base and no previous file')
        others = [m for m in prev['matches'] if m.get('leagueId') != 'egy.1']
        from_day, through_day = prev['fromDay'], prev['throughDay']
        sources['espn'] = dict(prev.get('sources', {}).get('espn', {}), status='stale')
    # 2) Egypt
    egy = []; egy_ok = True
    try:
        upcoming = goal(f'/leagues/{EGY_LEAGUE}/fixtures?limit=100')['data']
        recent = goal(f'/leagues/{EGY_LEAGUE}/results?limit=30')['data']
        seen = {}
        for x in upcoming + recent:
            if x.get('leagueYear') != '2026/2027': continue
            seen[x['id']] = x
        egy = [egypt_match(x) for x in seen.values() if from_day <= cairo_day(x['kickoffUtc'])]
        if len(egy) < 5: raise RuntimeError('too few egypt matches')
        sources['egypt'] = {'status': 'ok', 'fetchedAt': now.isoformat(), 'sourceUrl': 'https://goal-api.com/coverage/egypt-premier-league-api', 'license': 'GOAL API free tier', 'latestDay': max(m['day'] for m in egy)}
    except Exception as e:
        egy_ok = False
        print('egypt failed', e)
        if prev:
            egy = [m for m in prev['matches'] if m.get('leagueId') == 'egy.1' and from_day <= m['day']]
            sources['egypt'] = dict(prev.get('sources', {}).get('egypt', {}), status='stale')
        else:
            sources['egypt'] = {'status': 'unavailable'}
    # 3) live / final overlay on the ESPN matches
    pool = []; overlay_ok = True
    try:
        pool += goal('/fixtures/live')['data']
        if HOURLY and (state['remaining'] is None or state['remaining'] > 250):
            pool += goal_pages(f'/fixtures/date/{today.isoformat()}', 12)
            if now.astimezone(CAIRO).hour < 8:
                pool += goal_pages(f'/fixtures/date/{(today - dt.timedelta(days=1)).isoformat()}', 12)
    except Exception as e:
        overlay_ok = False
        print('overlay failed', e)
    prev_by_id = {m['id']: m for m in (prev or {}).get('matches', [])}
    matched = 0
    for m in others:
        # carry the previous status/score when this run had no fresh data for it
        p = prev_by_id.get(m['id'])
        if p:
            for k in ('status', 'homeScore', 'awayScore', 'minute'):
                if k in p and p.get('status') == 'FINISHED': m[k] = p[k]
        mk = parse(m['kickoff'])
        best = None
        for x in pool:
            if abs((parse(x['kickoffUtc']) - mk).total_seconds()) > 1800: continue
            s = min(sim(m['home'], x['homeTeamName']), sim(m['away'], x['awayTeamName']))
            if s >= 0.6 and (not best or s > best[0]): best = (s, x)
        if best:
            matched += 1
            for k in ('status', 'homeScore', 'awayScore', 'minute'): m.pop(k, None)
            apply_live(m, best[1])
            if best[1].get('matchRound') and not m.get('round'): m['round'] = str(best[1]['matchRound'])
            if best[1].get('matchStadium'): m['venue'] = best[1]['matchStadium']
    allm = others + egy
    details = {}
    try:
        details = build_details(egy, now) if (egy_ok and KEY) else json.load(open(DETAILS_OUT, encoding='utf-8')).get('details', {})
    except Exception as ex:
        print('details step failed', ex)
    allm.sort(key=lambda m: (m['kickoff'], m['id']))
    if len(allm) < 50:
        sys.exit('refusing to write a tiny file (%d)' % len(allm))
    # validate before publish: never replace a good file with a clearly worse one
    problems = []
    if not base_ok: problems.append('espn source failed, kept previous ESPN matches')
    if not egy_ok: problems.append('goal source failed, kept previous Egypt matches')
    if prev:
        pm = [m for m in prev.get('matches', []) if m.get('day', '') >= from_day]
        if pm and len(allm) < 0.6 * len(pm):
            write_status(now, False, problems + ['new file has %d matches vs %d before, kept old file' % (len(allm), len(pm))])
            sys.exit('validation failed: far fewer matches, old file kept')
        lost = {m.get('leagueId') for m in pm} - {m.get('leagueId') for m in allm}
        if lost:
            write_status(now, False, problems + ['league(s) vanished: ' + ','.join(sorted(str(x) for x in lost)) + ', old file kept'])
            sys.exit('validation failed: league missing, old file kept')
    write_status(now, True, problems)
    out = {'schema': 1, 'generatedAt': now.isoformat(), 'timezone': 'Africa/Cairo', 'partial': not (base_ok and egy_ok),
           'fromDay': from_day, 'throughDay': through_day, 'sources': sources, 'matches': allm}
    try:
        old = json.load(open(DETAILS_OUT, encoding='utf-8'))
    except Exception:
        old = None
    if details != (old or {}).get('details') or not old:
        json.dump({'schema': 1, 'generatedAt': now.isoformat(), 'details': details}, open(DETAILS_OUT, 'w', encoding='utf-8'), ensure_ascii=False, separators=(',', ':'))
    # only rewrite when content changed or the file is older than 60 minutes
    def core(o): return json.dumps({k: v for k, v in o.items() if k not in ('generatedAt',)}, sort_keys=True, ensure_ascii=False)
    if prev and core(prev) == core(out):
        age = (now - parse(prev['generatedAt'])).total_seconds()
        if age < 3600:
            print('unchanged, kept file'); return
    json.dump(out, open(OUT, 'w', encoding='utf-8'), ensure_ascii=False, separators=(',', ':'))
    print(f"wrote {len(allm)} matches (egypt {len(egy)}, overlay matched {matched}/{len(others)}), api calls {state['calls']}, remaining {state['remaining']}")

if __name__ == '__main__':
    main()

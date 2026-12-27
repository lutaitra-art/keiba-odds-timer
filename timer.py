#!/usr/bin/env python3
"""Public timer: dispatch the private collection workflow every 5 minutes on race days.

Contains no racing data. Needs secret DISPATCH_TOKEN (fine-grained PAT, Actions: write,
limited to the private repository). Logs never print the token or response bodies.
"""
import datetime as dt, json, os, sys, time, urllib.request, urllib.error

JST = dt.timezone(dt.timedelta(hours=9))
TARGET = os.environ.get('TARGET_REPO', 'lutaitra-art/keiba-odds')
WORKFLOW = 'collect_raceday.yml'
SPECIAL = set()
for line in open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'special_days.txt'), encoding='utf-8'):
    s = line.split('#')[0].strip()
    if s: SPECIAL.add(s)
START = (8, 30)
END = (16, 59)
MAX_SECONDS = 5 * 3600 + 30 * 60
T0 = time.time()

def now(): return dt.datetime.now(JST)
def log(m): print(f"{now():%Y-%m-%d %H:%M:%S} {m}", flush=True)

def race_day(d):
    return d.weekday() >= 5 or f'{d:%Y-%m-%d}' in SPECIAL

def in_window(n):
    return race_day(n.date()) and START <= (n.hour, n.minute) <= END

def api(method, path, body=None, token=None):
    token = token or os.environ['DISPATCH_TOKEN']
    req = urllib.request.Request('https://api.github.com' + path, method=method,
        data=json.dumps(body).encode() if body is not None else None,
        headers={'Authorization': 'Bearer ' + token,
                 'Accept': 'application/vnd.github+json', 'X-GitHub-Api-Version': '2022-11-28'})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return r.status, r.read().decode()
    except urllib.error.HTTPError as e:
        return e.code, ''

def dispatch_private():
    st, _ = api('POST', f'/repos/{TARGET}/actions/workflows/{WORKFLOW}/dispatches', {'ref': 'main'})
    log(f'dispatch private collection: HTTP {st}')
    return st == 204

def handover():
    repo = os.environ['GITHUB_REPOSITORY']
    st, _ = api('POST', f'/repos/{repo}/actions/workflows/timer.yml/dispatches', {'ref': 'main'}, os.environ.get('GITHUB_TOKEN'))
    log(f'handover: HTTP {st}')

def main():
    if not os.environ.get('DISPATCH_TOKEN'):
        log('DISPATCH_TOKEN not set; nothing to do'); return 1
    log('timer start')
    while True:
        n = now()
        if in_window(n):
            dispatch_private()
        else:
            log('outside race-day window; idle')
        if time.time() - T0 > MAX_SECONDS:
            handover(); log('time limit; end'); return 0
        n = now()
        nxt = n.replace(second=15, microsecond=0) + dt.timedelta(minutes=(5 - n.minute % 5))
        if n.minute % 5 == 0 and n.second < 15:
            nxt = n.replace(second=15, microsecond=0)
        # outside the window, wake less often to keep logs small, but still every 5 min near the start
        time.sleep(max(1, (nxt - now()).total_seconds()))

if __name__ == '__main__':
    sys.exit(main())


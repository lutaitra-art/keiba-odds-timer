#!/usr/bin/env python3
"""Public timer: dispatch the private collection workflow every 5 minutes on race days.

Contains no racing data. Needs secret DISPATCH_TOKEN (fine-grained PAT, Actions: write,
limited to the private repository). Logs never print the token or response bodies.

Session design (2026-12-27):
- A run stays alive only on a race day (Sat/Sun/special_days.txt) until 16:59 JST.
  Started before 08:30 it waits; from 08:30 to 16:59 it dispatches every 5 minutes;
  after 16:59, or on a non-race day, it exits at once. No all-night running.
- Before the job time limit it hands the session over to a new run of this workflow
  (retried), which continues the same session.
- Duplicate runs are prevented by the workflow concurrency group.
- Test mode (inputs test=true): ignores day/time, dispatches the private workflow twice
  5 minutes apart with dry_run=true, then hands over to a probe run that only logs and exits.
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
MAX_SECONDS = int(os.environ.get('TIMER_MAX_SECONDS') or 5 * 3600 + 30 * 60)
T0 = time.time()
TEST = os.environ.get('TEST', '').lower() == 'true'
PROBE = os.environ.get('HANDOVER_PROBE', '').lower() == 'true'

def now(): return dt.datetime.now(JST)
def log(m): print(f"{now():%Y-%m-%d %H:%M:%S} {m}", flush=True)
def truthy(v): return str(v).lower() == 'true'

def race_day(d):
    if f'{d:%Y-%m-%d}' in ('2027-01-02', '2027-01-03'): return False
    return d.weekday() >= 5 or f'{d:%Y-%m-%d}' in SPECIAL

def in_window(n):
    return race_day(n.date()) and START <= (n.hour, n.minute) <= END

def session_active(n):
    return race_day(n.date()) and (n.hour, n.minute) <= END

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
    except Exception as e:
        return 0, type(e).__name__

def dispatch_private(dry=False):
    body = {'ref': 'main'}
    if dry: body['inputs'] = {'dry_run': 'true'}
    for k in range(3):
        st, _ = api('POST', f'/repos/{TARGET}/actions/workflows/{WORKFLOW}/dispatches', body)
        log(f'dispatch private collection{" (dry_run)" if dry else ""}: HTTP {st}')
        if st == 204: return True
        time.sleep(10 * (k + 1))
    return False

def handover(inputs=None):
    repo = os.environ['GITHUB_REPOSITORY']
    body = {'ref': os.environ.get('GITHUB_REF_NAME') or 'main'}
    if inputs: body['inputs'] = inputs
    for k in range(3):
        st, _ = api('POST', f'/repos/{repo}/actions/workflows/timer.yml/dispatches', body, os.environ.get('GITHUB_TOKEN'))
        log(f'handover: HTTP {st}')
        if st == 204: return True
        time.sleep(10 * (k + 1))
    return False

def sleep_to_next_slot():
    n = now()
    nxt = n.replace(second=15, microsecond=0) + dt.timedelta(minutes=(5 - n.minute % 5))
    if n.minute % 5 == 0 and n.second < 15:
        nxt = n.replace(second=15, microsecond=0)
    time.sleep(max(1, (nxt - now()).total_seconds()))

def run_test():
    log('TEST start: two dry-run dispatches 5 minutes apart, then handover probe')
    ok1 = dispatch_private(dry=True)
    time.sleep(300)
    ok2 = dispatch_private(dry=True)
    okh = handover({'handover_probe': 'true'})
    log(f'TEST end: first={ok1} second={ok2} handover={okh}')
    return 0 if (ok1 and ok2 and okh) else 1

def main():
    if PROBE:
        log('handover probe: successor started; exiting'); return 0
    if not os.environ.get('DISPATCH_TOKEN'):
        log('DISPATCH_TOKEN not set; nothing to do'); return 1
    if TEST:
        return run_test()
    n = now()
    if not session_active(n):
        log('not a race-day session (non-race day or after 16:59 JST); exit'); return 0
    log('timer session start')
    last_slot = None
    while True:
        n = now()
        if not session_active(n):
            log('session end (after 16:59 JST)'); return 0
        slot = n.replace(second=0, microsecond=0)
        if in_window(n):
            if slot != last_slot:
                dispatch_private(); last_slot = slot
        else:
            log('before 08:30 JST; waiting')
        if time.time() - T0 > MAX_SECONDS:
            n = now()
            if session_active(n):
                ok = handover()
                log('time limit; handed over' if ok else 'time limit; handover FAILED')
                return 0 if ok else 1
            return 0
        sleep_to_next_slot()

if __name__ == '__main__':
    sys.exit(main())

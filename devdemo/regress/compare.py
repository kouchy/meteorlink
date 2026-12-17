import json, sys, re
S = sys.argv[1]; SUF = sys.argv[2] if len(sys.argv) > 2 else ''
a, b = json.load(open(S + '/res/main' + SUF + '.json')), json.load(open(S + '/res/new' + SUF + '.json'))
def clean(l):   # requests only, noise removed
    out = []
    for x in l:
        x = re.sub(r'frame\.png\?.*', 'frame.png', x)
        if re.match(r'GET /api/gt\?', x): continue
        x = re.sub(r'"ts": ?[\d.]+', '"ts":N', x)
        out.append(x)
    return out
for sec in sorted(set(a) | set(b)):
    A, B = a.get(sec), b.get(sec)
    if not isinstance(A, dict) or not isinstance(B, dict):
        if A != B: print("== %s: main=%r new=%r" % (sec, str(A)[:300], str(B)[:300]))
        continue
    for k in sorted(set(A) | set(B)):
        x, y = A.get(k), B.get(k)
        if x is None: print("[%s] %s ONLY IN NEW: %s" % (sec, k, y[:1])); continue
        if y is None: print("[%s] %s ONLY IN MAIN: %s" % (sec, k, x)); continue
        if clean(x) != clean(y):
            print("[%s] %s DIFF\n    main: %s\n    new : %s" % (sec, k, clean(x), clean(y)))
        elif any(s.startswith('!!') for s in y): print("[%s] %s ERR both: %s" % (sec, k, y))
print("errors main:", a.get('errors')); print("errors new:", b.get('errors'))
print("controls: main", sum(len(v) for v in a.values() if isinstance(v, dict)), "new", sum(len(v) for v in b.values() if isinstance(v, dict)))

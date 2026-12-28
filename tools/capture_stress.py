"""Temporary: how often does a capture come back wrong, and what does it look like?"""
import sys, time, threading
from pathlib import Path
import runpy
src = Path("tools/windows_check.py").read_text("utf-8")
head, rest = src.split('    after = grabber.grab(full)\n', 1)
probe = '''
    T0 = time.monotonic(); odd = []; n = 0
    levels = {}
    while time.monotonic() - T0 < 45:
        shot = grabber.grab(full); n += 1
        d = int((cv2.absdiff(before, shot).max(axis=2) > 8).sum())
        if d > 400:
            odd.append((round(time.monotonic() - T0, 2), d, round(float(shot.mean()), 1), int(shot.max())))
            if len(odd) < 6: cv2.imwrite(str(out / f"odd-{len(odd)}.png"), shot)
        if n % 40 == 0: hud.toggle_live(); pump(0.05); hud.toggle_live()
        pump(0.02)
    print("PROBE grabs", n, "odd", len(odd), odd[:20], flush=True)
'''
tail = '\nfinally:' + rest.split('\nfinally:', 1)[1]
code = (head + probe + tail).replace("__file__", repr(str(Path("tools/windows_check.py").resolve())))
exec(compile(code, "stress", "exec"), {"__name__": "__main__"})

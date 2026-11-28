"""Move each servo with a slider in a window.

    python tools/servo_sliders.py [--port COM3]

One slider per servo, in raw angles (0-180). "Limit to configured range" (on
by default) keeps each slider within that servo's min / max from
config/hardware.yaml; untick it to reach the full 0-180 and find the real
mechanical limits (calibrate.py saves them). Click a slider and use the arrow
keys to nudge it 1 degree. Angles are sent at most 40 times a second, so a fast
drag jumps the servo at its full speed; drag gently near the jaw's stops.
All servos go to rest on start and on exit (closing the window, or Ctrl+C).
"""

from __future__ import annotations

import signal
import sys
import tkinter as tk

from _bench import Bench, run_tool

SEND_INTERVAL_MS = 25  # 40 Hz, the same as the main app's output rate


def run(bench: Bench) -> None:
    root = tk.Tk()
    root.title("Servo sliders")
    limit = tk.BooleanVar(value=True)
    angles = {name: tk.IntVar(value=s.rest) for name, s in bench.servos.items()}  # Bench sent everything to rest
    sent = {name: s.rest for name, s in bench.servos.items()}
    sliders: dict[str, tk.Scale] = {}

    def apply_limits() -> None:
        for name, s in bench.servos.items():
            lo, hi = (s.min, s.max) if limit.get() else (0, 180)
            sliders[name].configure(from_=lo, to=hi)
            angles[name].set(min(hi, max(lo, angles[name].get())))

    def rest(name: str) -> None:
        angles[name].set(bench.servos[name].rest)

    for row, (name, s) in enumerate(bench.servos.items()):
        tk.Label(root, text=name, font=("", 12, "bold"), width=5, anchor="w").grid(row=row, column=0, padx=(12, 4))
        sliders[name] = tk.Scale(root, variable=angles[name], orient="horizontal", length=480, from_=0, to=180)
        sliders[name].grid(row=row, column=1, pady=4)
        tk.Label(root, text=f"rest {s.rest}   min {s.min}   max {s.max}", width=24, anchor="w").grid(row=row, column=2)
        tk.Button(root, text="Rest", command=lambda n=name: rest(n)).grid(row=row, column=3, padx=(4, 12))

    bottom = tk.Frame(root)
    bottom.grid(row=len(angles), column=0, columnspan=4, sticky="we", padx=12, pady=8)
    tk.Checkbutton(bottom, text="Limit to configured range", variable=limit, command=apply_limits).pack(side="left")
    tk.Button(bottom, text="All to rest", command=lambda: [rest(n) for n in angles]).pack(side="right")
    root.bind_all("<KeyPress-q>", lambda _event: root.quit())
    root.bind_all("<KeyPress-Q>", lambda _event: root.quit())
    replies = tk.Label(root, justify="left", anchor="w", font=("Consolas", 9))
    replies.grid(row=len(angles) + 1, column=0, columnspan=4, sticky="we", padx=12, pady=(0, 8))
    apply_limits()

    def tick() -> None:
        """Send each angle that changed since the last tick, and show what the Arduino said."""
        for name, var in angles.items():
            if var.get() != sent[name]:
                sent[name] = var.get()
                bench.send_angle(name, sent[name])
        replies.configure(text="From Arduino:\n" + "\n".join(bench.received()[-3:]))
        root.after(SEND_INTERVAL_MS, tick)

    # Tk swallows KeyboardInterrupt inside callbacks, so make Ctrl+C in the
    # terminal close the window instead. tick() keeps Python running often
    # enough for the handler to fire.
    signal.signal(signal.SIGINT, lambda *_: root.quit())
    tick()
    try:
        root.mainloop()
    finally:
        signal.signal(signal.SIGINT, signal.default_int_handler)
        try:
            root.destroy()
        except tk.TclError:  # already gone (the window was closed)
            pass


if __name__ == "__main__":
    sys.exit(run_tool(__doc__.splitlines()[0], run))

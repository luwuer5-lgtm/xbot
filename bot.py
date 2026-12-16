"""Altare entry point: admin panel (on $PORT) + X bot + Telegram bot.

Altare start command stays `python bot.py`. Singapore needs no proxy,
so BROWSER_PROXY is left unset. DRY_RUN defaults to true in app.py/.env.
"""
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
PY = sys.executable
# Browsers live next to the app (installed at runtime, not during build,
# because Altare's build step ran out of disk installing Chromium).
os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", os.path.join(HERE, ".pw-browsers"))


def ensure_browser():
    path = os.environ["PLAYWRIGHT_BROWSERS_PATH"]
    if os.path.isdir(path) and any(n.startswith("chromium") for n in os.listdir(path)):
        return
    print("[LAUNCH] installing Chromium into", path, flush=True)
    subprocess.run([PY, "-m", "playwright", "install", "chromium"], cwd=HERE, check=False)


def spawn(name, args):
    print(f"[LAUNCH] starting {name}: {' '.join(args)}", flush=True)
    return name, subprocess.Popen([PY] + args, cwd=HERE)


def main():
    ensure_browser()
    subprocess.run([PY, "app.py", "init"], cwd=HERE, check=False)
    port = os.getenv("PORT", "5050")
    procs = [
        spawn("admin", ["app.py", "admin", "--host", "0.0.0.0", "--port", port]),
        spawn("xbot", ["app.py", "bot"]),
        spawn("tgbot", ["tg_bot.py"]),
    ]
    while True:
        for i, (name, proc) in enumerate(procs):
            code = proc.poll()
            if code is not None:
                print(f"[LAUNCH] {name} exited ({code}), restarting in 10s", flush=True)
                time.sleep(10)
                args = {"admin": ["app.py", "admin", "--host", "0.0.0.0", "--port", port],
                        "xbot": ["app.py", "bot"], "tgbot": ["tg_bot.py"]}[name]
                procs[i] = spawn(name, args)
        time.sleep(5)


if __name__ == "__main__":
    main()

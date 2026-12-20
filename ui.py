import re
from itertools import cycle
from pathlib import Path
from shutil import get_terminal_size
from sys import stdout
from threading import Thread
from time import sleep

from requests import get

from .color import Color

c = Color()

_RING = [0x01, 0x08, 0x10, 0x20, 0x80, 0x40, 0x04, 0x02]
_SNAKE_LEN = 4
SNAKE = [
    chr(0x2800 + sum(_RING[(i + k) % len(_RING)] for k in range(_SNAKE_LEN)))
    for i in range(len(_RING))
]


ANSI = re.compile(r"\x1b\[[0-9;]*m")


def fit(text: str, width: int) -> str:
    out = []
    visible = 0
    i = 0
    while i < len(text):
        m = ANSI.match(text, i)
        if m:
            out.append(m.group())
            i = m.end()
            continue
        if visible >= width:
            break
        out.append(text[i])
        visible += 1
        i += 1
    return "".join(out) + c.RESET


def spin(fn, msg, delay: float = 0.08):
    box = {}

    def target():
        try:
            box["value"] = fn()
        except BaseException as e:
            box["error"] = e

    worker = Thread(target=target, daemon=True)
    worker.start()

    try:
        for frame in cycle(SNAKE):
            if not worker.is_alive():
                break
            text = fit(msg() if callable(msg) else msg, get_terminal_size().columns - 4)
            stdout.write(f"\r\033[K{c.CYAN}{frame}{c.RESET} {text}")
            stdout.flush()
            sleep(delay)
    except KeyboardInterrupt:
        stdout.write("\r\033[K")
        stdout.flush()
        raise

    worker.join()
    stdout.write("\r\033[K")
    stdout.flush()

    if "error" in box:
        raise box["error"]
    return box.get("value")


def downloadFile(url: str, dest: str, label: str, headers: dict | None = None):
    state = {"done": 0, "total": 0}

    def run():
        with get(url, headers=headers, stream=True, timeout=60) as resp:
            resp.raise_for_status()
            state["total"] = int(resp.headers.get("Content-Length", 0))
            Path(dest).parent.mkdir(parents=True, exist_ok=True)
            with open(dest, "wb") as f:
                for chunk in resp.iter_content(1 << 20):
                    f.write(chunk)
                    state["done"] += len(chunk)

    def msg() -> str:
        got = state["done"] / 1048576
        if state["total"]:
            return f"{c.YELLOW}{label} {got:.1f}/{state['total'] / 1048576:.1f} MB{c.RESET}"
        return f"{c.YELLOW}{label} {got:.1f} MB{c.RESET}"

    try:
        spin(run, msg)
    except BaseException:
        Path(dest).unlink(missing_ok=True)
        raise
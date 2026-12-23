"""Draw docs/assets/router.gif from one real benchmark record, so the animation shows what the router actually did.

    python docs/make_gif.py benchmarks/results/<run>/acs.jsonl <record number>

Needs Pillow (`pip install pillow`)."""
import json
import sys
from pathlib import Path
from urllib.parse import urlparse

from PIL import Image, ImageDraw, ImageFont

W, ROW = 760, 46
BG, TEXT, DIM, BOX, GOOD, BAD = "#0d1117", "#e6edf3", "#8b949e", "#161b22", "#3fb950", "#f85149"
WHY = {"ok": "got the page", "blocked": "blocked", "shell": "empty JavaScript shell", "timeout": "timed out",
       "error": "failed", "fatal": "gave a final error", "busy": "machine busy", "missing": "not installed"}


def font(size: int, mono: bool = False):
    for name in (("consola.ttf", "DejaVuSansMono.ttf") if mono else ("segoeui.ttf", "DejaVuSans.ttf")):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            pass
    return ImageFont.load_default(size)


def frame(record: dict, shown: int, waiting: bool, height: int) -> Image.Image:
    img = Image.new("RGB", (W, height), BG)
    d = ImageDraw.Draw(img)
    host = urlparse(record["url"]).netloc
    d.text((24, 18), f'crawl("https://{host}/…")', font=font(20, mono=True), fill=TEXT)
    steps = [s.split(":", 1) for s in record["layers_tried"]]
    for i, (layer, verdict) in enumerate(steps[:shown]):
        y = 62 + i * ROW
        last_waiting = waiting and i == shown - 1
        colour = DIM if last_waiting else GOOD if verdict == "ok" else BAD
        d.rounded_rectangle((24, y, W - 24, y + ROW - 10), radius=8, fill=BOX, outline=colour)
        d.text((40, y + 6), f"{i + 1}. {layer}", font=font(18, mono=True), fill=TEXT)
        d.text((330, y + 6), "trying…" if last_waiting else WHY.get(verdict, verdict), font=font(18), fill=colour)
    if shown == len(steps) and not waiting:
        d.text((24, 62 + len(steps) * ROW + 6), f"Page delivered in {record['latency_ms'] / 1000:.1f} s, "
               f"after {len(steps)} method(s).", font=font(18), fill=TEXT)
    return img


def main(log: str, number: str) -> None:
    records = [json.loads(line) for line in Path(log).read_text(encoding="utf-8").splitlines() if line.strip()]
    record = next(r for r in records if r["i"] == int(number) and r["pass"] == 1)
    steps = record["layers_tried"]
    height = 62 + len(steps) * ROW + 46
    frames, times = [frame(record, 0, False, height)], [700]
    for i in range(1, len(steps) + 1):
        frames += [frame(record, i, True, height), frame(record, i, False, height)]
        times += [600, 700]
    times[-1] = 3500
    out = Path(__file__).resolve().parent / "assets" / "router.gif"
    out.parent.mkdir(exist_ok=True)
    frames[0].save(out, save_all=True, append_images=frames[1:], duration=times, loop=0, optimize=True)
    print(out, out.stat().st_size // 1024, "KB,", record["url"], steps)


if __name__ == "__main__":
    main(*sys.argv[1:3])

"""Turns captured command output (docs/evidence/<day>/raw/*.txt) into terminal-style PNG screenshots.

Each .txt becomes an HTML page that looks like a terminal window; Chrome (headless) takes the
screenshot. The text is the real, unedited output captured from AWS and the cluster.
Usage: python3 docs/evidence/shots.py docs/evidence/2026-12-03
"""
import html
import pathlib
import subprocess
import sys

CHROME = "/mnt/c/Program Files/Google/Chrome/Application/chrome.exe"
WIN_DIR = pathlib.Path("/mnt/c/Users/NAYAN/AppData/Local/Temp/eks-shots")
WIN_DIR_DOS = r"C:\Users\NAYAN\AppData\Local\Temp\eks-shots"

PAGE = """<!doctype html><html><head><meta charset="utf-8"><style>
body {{ margin: 0; background: #e9edf2; font-family: Segoe UI, sans-serif; }}
.win {{ margin: 14px; border-radius: 8px; overflow: hidden; box-shadow: 0 2px 10px #0003; background: #0f1720; }}
.bar {{ background: #26303b; color: #c9d4df; font-size: 13px; padding: 7px 12px; display: flex; gap: 8px; align-items: center; }}
.dot {{ width: 11px; height: 11px; border-radius: 50%; display: inline-block; }}
pre {{ margin: 0; padding: 12px 14px; color: #d7e0ea; font: 13px/1.45 Consolas, 'Cascadia Mono', monospace; white-space: pre-wrap; word-break: break-all; }}
.cmd {{ color: #7ee787; font-weight: bold; }}
.bad {{ color: #ff8c8c; }}
.good {{ color: #8fd3ff; }}
</style></head><body><div class="win"><div class="bar">
<span class="dot" style="background:#ff5f57"></span><span class="dot" style="background:#febc2e"></span>
<span class="dot" style="background:#28c840"></span><span style="margin-left:8px">{title}</span></div>
<pre>{body}</pre></div></body></html>"""

BAD = ("denied", "Denied", "forbidden", "Forbidden", "Error", "error", "FAIL", "OOMKilled", "AccessDenied",
       "NOT_AUTHORIZED", "Unauthorized", "blocked", "503")
GOOD = ("Healthy", "Running", "Ready", "READY", "ENABLED", "created", "Synced", "200", "complete", "Verified")


def colour(line: str) -> str:
    esc = html.escape(line)
    if line.startswith("$"):
        return f'<span class="cmd">{esc}</span>'
    if line.rstrip().endswith(": 0") or "0 errors" in line:  # "errors: 0" is good news
        return f'<span class="good">{esc}</span>'
    if any(w in line for w in BAD):
        return f'<span class="bad">{esc}</span>'
    if any(w in line for w in GOOD):
        return f'<span class="good">{esc}</span>'
    return esc


def main(day: str) -> None:
    raw = pathlib.Path(day) / "raw"
    out = pathlib.Path(day) / "screenshots"
    out.mkdir(exist_ok=True)
    WIN_DIR.mkdir(parents=True, exist_ok=True)
    for txt in sorted(raw.glob("*.txt")):
        lines = txt.read_text(errors="replace").rstrip("\n").splitlines()
        width = min(1500, max(900, 9 * max((len(l) for l in lines), default=80) // 1 + 60))
        # wrapped lines: estimate rows at the chosen width
        cols = (width - 60) // 7.2
        rows = sum(max(1, int(len(l) // cols) + 1) for l in lines)
        height = int(rows * 19 + 80)
        page = PAGE.format(title=html.escape(f"{txt.stem}  -  captured 2026-12-03 (run day 2)"),
                           body="\n".join(colour(l) for l in lines))
        (WIN_DIR / f"{txt.stem}.html").write_text(page, encoding="utf-8")
        subprocess.run([CHROME, "--headless=new", "--disable-gpu", "--hide-scrollbars",
                        f"--user-data-dir={WIN_DIR_DOS}\\profile", f"--window-size={width},{height}",
                        f"--screenshot={WIN_DIR_DOS}\\{txt.stem}.png", f"file:///{WIN_DIR_DOS}/{txt.stem}.html".replace("\\", "/")],
                       capture_output=True, timeout=120)
        png = WIN_DIR / f"{txt.stem}.png"
        if png.exists():
            (out / png.name).write_bytes(png.read_bytes())
            print(f"screenshots/{png.name}  {width}x{height}")
        else:
            print(f"FAILED {txt.name}")


if __name__ == "__main__":
    main(sys.argv[1])

"""
Karvis Automation Engine ("The Hands").

Executes desktop actions from text/voice commands and uses Tesseract OCR
to read the screen, locate target text, and calculate click coordinates.

Can also be run standalone as a text-command bot:
    python automation_bot.py
"""
import ctypes
import os
import re
import shutil
import time
import webbrowser

# Set DPI-awareness BEFORE importing pyautogui so screenshot & click coordinates match.
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass

import pyautogui

# ===================== CONFIG =====================
# Leave empty to auto-detect from PATH or default Windows install locations.
TESSERACT_PATH = os.environ.get("TESSERACT_PATH", "")
GITHUB_USER = os.environ.get("KARVIS_GITHUB_USER", "kavya06joshi")

STEP_DELAY = 0.2            # pause between steps in a multi-step sequence
BROWSER_LOAD_DELAY = 0.0    # live voice mode: user speaks next step when page is ready
APP_LOAD_DELAY = 0.0
MIN_CONFIDENCE = 30         # ignore low-confidence OCR words
FIND_TIMEOUT = 4.0          # seconds to keep scanning screen for target text
SCROLL_PER_SCREEN = 1200    # mouse wheel units per scroll command

SITES = {                   # "open <name>" website shortcuts
    "github": "https://github.com",
    "youtube": "https://youtube.com",
    "gmail": "https://mail.google.com",
    "google": "https://google.com",
    "whatsapp": "https://web.whatsapp.com",
    "chatgpt": "https://chatgpt.com",
    "claude": "https://claude.ai",
}
# ==================================================

HERE = os.path.dirname(os.path.abspath(__file__))

pyautogui.FAILSAFE = True   # slam mouse into any screen corner to abort immediately
pyautogui.PAUSE = 0.05


def _find_tesseract():
    """Locate the Tesseract OCR executable on Windows or PATH."""
    candidates = [
        TESSERACT_PATH,
        shutil.which("tesseract"),
        r"C:\Program Files\Tesseract-OCR\tesseract.exe",
        r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe",
    ]
    for path in candidates:
        if path and os.path.exists(path):
            return path
    return None


try:
    import pytesseract

    _tess_exe = _find_tesseract()
    if _tess_exe:
        pytesseract.pytesseract.tesseract_cmd = _tess_exe
        OCR_OK = True
    else:
        OCR_OK = False
        print(
            "Warning: Tesseract-OCR executable not found. "
            "Screen text clicking ('click <text>') will be disabled.\n"
            "Install from https://github.com/UB-Mannheim/tesseract/wiki "
            "or set TESSERACT_PATH."
        )
except ImportError:
    pytesseract = None
    OCR_OK = False
    print("OCR missing -> pip install pytesseract  (and install Tesseract-OCR)")


# ------------------------------------------------------------------
# Command registry
# ------------------------------------------------------------------
COMMANDS = []


def command(*patterns):
    """Register a function for one or more regex patterns.
    Regex capture groups are passed to the function as arguments.
    """
    def wrap(fn):
        for p in patterns:
            COMMANDS.append((re.compile(p), fn))
        return fn
    return wrap


def normalize(step):
    """Lowercase and collapse whitespace in a command string."""
    step = step.strip().lower()
    return re.sub(r"\s+", " ", step)


def run_step(step):
    """Match and execute a single command string. Returns True if it succeeded."""
    raw = normalize(step)
    if not raw:
        return False
    for pattern, fn in COMMANDS:
        m = pattern.fullmatch(raw)
        if m:
            try:
                result = fn(*m.groups())
                return result is not False
            except pyautogui.FailSafeException:
                raise
            except Exception as e:
                print(f"  -> Error in '{raw}': {type(e).__name__}: {e}")
                return False
    print(f"  -> Not recognized: '{raw}'  (type 'help' to see commands)")
    return False


def run_sequence(steps):
    """Run a list of comma-separated command steps in order."""
    print(f"\nRunning {len(steps)} step(s)...")
    for i, step in enumerate(steps, 1):
        print(f"  Step {i}: {step}")
        ok = run_step(step)
        if not ok:
            print(f"  !! Step {i} failed, stopping the sequence.")
            return False
        time.sleep(STEP_DELAY)
    print("Done.\n")
    return True


# ------------------------------------------------------------------
# OCR engine: read screen with Tesseract, return click coordinates
# ------------------------------------------------------------------
def find_matches(target):
    """Return all bounding-box center coordinates where `target` appears on screen."""
    shot = pyautogui.screenshot()
    sw, sh = pyautogui.size()
    kx, ky = sw / shot.size[0], sh / shot.size[1]
    data = pytesseract.image_to_data(shot, output_type=pytesseract.Output.DICT)

    words = []
    for i, t in enumerate(data["text"]):
        t = t.strip()
        try:
            conf = float(data["conf"][i])
        except ValueError:
            conf = -1
        if t and conf >= MIN_CONFIDENCE:
            words.append((
                t,
                data["left"][i],
                data["top"][i],
                data["width"][i],
                data["height"][i],
                (data["block_num"][i], data["par_num"][i], data["line_num"][i]),
            ))

    tokens = target.lower().split()
    found = []
    for s in range(len(words) - len(tokens) + 1):
        seq = words[s:s + len(tokens)]
        if all(w[5] == seq[0][5] for w in seq) and \
           all(tok in w[0].lower() for tok, w in zip(tokens, seq)):
            left = min(w[1] for w in seq)
            right = max(w[1] + w[3] for w in seq)
            top = min(w[2] for w in seq)
            bottom = max(w[2] + w[4] for w in seq)
            found.append({
                "x": int((left + right) / 2 * kx),
                "y": int((top + bottom) / 2 * ky),
                "text": " ".join(w[0] for w in seq),
            })
    return found, shot


def split_index(text):
    """Parse optional match index, e.g. 'solar #2' -> ('solar', 2)."""
    m = re.fullmatch(r"(.+?)\s*#(\d+)", text)
    return (m.group(1), int(m.group(2))) if m else (text, 1)


def locate(text, timeout=FIND_TIMEOUT):
    """Scan the screen until `text` is found or timeout expires."""
    if not OCR_OK:
        print("  -> OCR not available (install Tesseract-OCR to click screen text)")
        return None
    target, which = split_index(text)
    end = time.time() + timeout
    while True:
        matches, shot = find_matches(target)
        if matches:
            break
        if time.time() >= end:
            debug_path = os.path.join(HERE, "debug_screen.png")
            shot.save(debug_path)
            print(f"  -> '{target}' not found (saved {debug_path})")
            return None
        time.sleep(0.5)

    print(f"  -> Found {len(matches)} match(es) for '{target}':")
    for n, m in enumerate(matches, 1):
        marker = "  <== using this" if n == which else ""
        print(f"     #{n} at ({m['x']}, {m['y']}){marker}")
    if len(matches) > 1 and which == 1:
        print(f"  -> Several matches. Use '{target} #2', '#3'... to pick another.")
    if which > len(matches):
        print(f"  -> Only {len(matches)} match(es), '#{which}' does not exist")
        return None
    return matches[which - 1]


def act_on(text, action):
    """Locate `text` on screen via OCR and perform move/click/double/right."""
    m = locate(text)
    if not m:
        return False
    x, y = m["x"], m["y"]
    if action == "move":
        pyautogui.moveTo(x, y)
    elif action == "click":
        pyautogui.click(x, y)
    elif action == "double":
        pyautogui.doubleClick(x, y)
    elif action == "right":
        pyautogui.rightClick(x, y)
    return True


# ------------------------------------------------------------------
# Mouse commands (OCR based + cursor)
# ------------------------------------------------------------------
@command(r"find (.+)", r"move to (.+)", r"go to text (.+)")
def _find(t):
    return act_on(t, "move")


@command(r"click (.+)", r"press button (.+)", r"select (.+)")
def _click_text(t):
    return act_on(t, "click")


@command(r"double click (.+)")
def _dbl_text(t):
    return act_on(t, "double")


@command(r"right click (.+)")
def _right_text(t):
    return act_on(t, "right")


@command(r"click", r"left click")
def _click():
    pyautogui.click()


@command(r"double click")
def _dbl():
    pyautogui.doubleClick()


@command(r"right click")
def _right():
    pyautogui.rightClick()


@command(r"scroll (up|down)")
def _scroll(direction):
    """Scroll roughly one full screen up or down."""
    pyautogui.scroll(SCROLL_PER_SCREEN if direction == "up" else -SCROLL_PER_SCREEN)


@command(r"wait for (.+)")
def _wait_for(t):
    m = locate(t, timeout=30)
    return m is not None


@command(r"wait(?: (\d+(?:\.\d+)?))?(?: seconds?)?")
def _wait(sec):
    time.sleep(float(sec) if sec else 1)


# ------------------------------------------------------------------
# Keyboard / typing
# ------------------------------------------------------------------
@command(r"(?:write|type|search for|enter text) (.+)")
def _write(text):
    pyautogui.write(text, interval=0.02)


@command(r"press (.+)")
def _press(keys):
    parts = [k.strip() for k in re.split(r"\s*\+\s*|\s+", keys) if k.strip()]
    if len(parts) > 1:
        pyautogui.hotkey(*parts)
    else:
        pyautogui.press(parts[0])


@command(r"enter", r"press enter", r"submit")
def _enter():
    pyautogui.press("enter")


@command(r"escape", r"cancel", r"close popup")
def _esc():
    pyautogui.press("esc")


@command(r"copy")
def _copy():
    pyautogui.hotkey("ctrl", "c")
    time.sleep(0.2)


@command(r"paste")
def _paste():
    pyautogui.hotkey("ctrl", "v")


@command(r"cut")
def _cut():
    pyautogui.hotkey("ctrl", "x")


@command(r"select all")
def _sel_all():
    pyautogui.hotkey("ctrl", "a")


@command(r"undo")
def _undo():
    pyautogui.hotkey("ctrl", "z")


@command(r"redo")
def _redo():
    pyautogui.hotkey("ctrl", "y")


@command(r"save")
def _save():
    pyautogui.hotkey("ctrl", "s")


@command(r"refresh", r"reload")
def _refresh():
    pyautogui.press("f5")


@command(r"find in page", r"search page")
def _find_page():
    pyautogui.hotkey("ctrl", "f")


# ------------------------------------------------------------------
# Browser / tabs / windows
# ------------------------------------------------------------------
@command(r"new tab")
def _new_tab():
    pyautogui.hotkey("ctrl", "t")


@command(r"close tab")
def _close_tab():
    pyautogui.hotkey("ctrl", "w")


@command(r"(?:next|change|switch) tab")
def _next_tab():
    pyautogui.hotkey("ctrl", "tab")


@command(r"(?:previous|last) tab")
def _prev_tab():
    pyautogui.hotkey("ctrl", "shift", "tab")


@command(r"(?:go to |open )?tab (\d)")
def _tab_n(n):
    pyautogui.hotkey("ctrl", n)


@command(r"go back", r"back")
def _back():
    pyautogui.hotkey("alt", "left")


@command(r"go forward", r"forward")
def _forward():
    pyautogui.hotkey("alt", "right")


@command(r"address bar", r"focus address bar")
def _addr():
    pyautogui.hotkey("ctrl", "l")


@command(r"open repo (.+)")
def _repo(name):
    name = name.replace(" ", "-")
    webbrowser.open(f"https://github.com/{GITHUB_USER}/{name}")
    time.sleep(BROWSER_LOAD_DELAY)


@command(r"open (?:desktop|show desktop)", r"desktop", r"show desktop")
def _desktop():
    pyautogui.hotkey("win", "d")
    time.sleep(0.5)


@command(r"switch window", r"next window")
def _alt_tab():
    pyautogui.hotkey("alt", "tab")


@command(r"minimize")
def _min():
    pyautogui.hotkey("win", "down")


@command(r"close window", r"close app")
def _close_win():
    pyautogui.hotkey("alt", "f4")


# ------------------------------------------------------------------
# App flows (WhatsApp Desktop & general app launcher)
# ------------------------------------------------------------------
@command(r"open contact (.+)", r"whatsapp contact (.+)")
def _contact(name):
    pyautogui.hotkey("ctrl", "f")
    time.sleep(0.4)
    pyautogui.write(name, interval=0.02)
    time.sleep(1.0)
    pyautogui.press("down")
    pyautogui.press("enter")


@command(r"send")
def _send():
    pyautogui.press("enter")


# Generic 'open <anything>' must stay LAST among 'open ...' commands.
@command(r"open (.+)")
def _open(name):
    """Open a known site, domain URL, or search Windows Start for any installed app."""
    if name in SITES:
        webbrowser.open(SITES[name])
        time.sleep(BROWSER_LOAD_DELAY)
    elif "." in name and " " not in name:
        webbrowser.open(f"https://{name}")
        time.sleep(BROWSER_LOAD_DELAY)
    else:
        pyautogui.press("win")
        time.sleep(0.8)
        pyautogui.write(name, interval=0.02)
        time.sleep(1.2)
        pyautogui.press("enter")
        time.sleep(APP_LOAD_DELAY)


# ------------------------------------------------------------------
# Help + standalone text loop
# ------------------------------------------------------------------
HELP = """
MOUSE (OCR on screen):   click <text> | find <text> | double click <text> | right click <text>
                         add #2, #3 to pick another match -> click readme #2
                         click | double click | right click   (at current cursor)
SCROLL:                  scroll down | scroll up
WAIT:                    wait 3 | wait for <text>
TYPING:                  write <text> | press enter | press ctrl+shift+t | copy | paste | cut
                         select all | undo | redo | save | refresh | find in page
BROWSER:                 open github | open <site.com> | open repo <name>
                         new tab | close tab | next tab | previous tab | tab 3 | back | forward
APPS:                    open <any app name>  e.g. open whatsapp, open chrome, open word
WINDOWS:                 open desktop | switch window | minimize | close window
WHATSAPP:                open contact <name> | send
Separate steps with commas. 'help' shows this, 'exit' quits.
Example: open github, open repo karvis, wait for readme, click readme
"""


def main():
    print("=" * 60)
    print("KARVIS AUTOMATION BOT  (type 'help' for commands, 'exit' to quit)")
    print("=" * 60)
    while True:
        cmd = input("\nEnter step(s): ").strip()
        if cmd.lower() in ("exit", "quit"):
            print("Goodbye!")
            break
        if cmd.lower() == "help":
            print(HELP)
            continue
        if not cmd:
            continue
        try:
            run_sequence([s for s in cmd.split(",") if s.strip()])
        except pyautogui.FailSafeException:
            print("\n!! Stopped by failsafe (mouse hit a screen corner).")


if __name__ == "__main__":
    main()

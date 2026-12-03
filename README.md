# Karvis — Voice & OCR Desktop Automation ("Hands via Audio")

**Karvis** lets you control your Windows computer hands-free using your voice. Think of it as giving your PC a pair of **hands driven by audio**: you speak a command, Karvis transcribes it using **Whisper** (offline) or **Google Speech Recognition** (online), and **Tesseract OCR + PyAutoGUI** reads your screen, calculates exact coordinates, and clicks, types, scrolls, or opens apps for you.

---

## How Karvis Works

```mermaid
flowchart LR
    A["Microphone Audio"] --> B["Speech-to-Text\n(Whisper OR Google)"]
    B --> C["Command Parser\n(Filters noise, fillers & maps keys)"]
    C --> D{"Needs screen text?"}
    D -- Yes --> E["Tesseract OCR\n(Reads screen & calculates X, Y)"]
    D -- No --> F["PyAutoGUI\n(Keys, scroll, apps, browser)"]
    E --> F
```

1. **Audio Capture (`voice_bot.py`)**:
   - **Hands-Free Mode (default):** Measures your room's background noise for 2 seconds, then automatically detects when you start and stop speaking (`Segmenter`). No button presses needed.
   - **Hotkey Mode (`--hotkey`):** Waits for **`Ctrl + Shift + R`**, **`F8`**, or **`Scroll Lock`** (powered by `pynput`, works without Administrator rights).
2. **Choose Either Audio Engine:**
   - **Whisper (`faster-whisper`)** — Runs **100% offline** on your machine (after the first model download). Great for privacy, no internet required, and includes noise/hallucination filtering.
   - **Google (`SpeechRecognition`)** — Runs **online** via Google's Web Speech API. Fast startup with zero local model download, and often great with Indian/regional English accents (`en-IN`).
3. **Smart Command Filtering (`understand()` in `voice_bot.py`)**:
   - Strips filler words (`"uh"`, `"hmm"`, `"please"`, `"can you"`), ignores normal background chatter or Whisper silence hallucinations (`"thank you"`), converts spoken shortcuts (`"control plus f"` -> `press ctrl+f`, `"tab three"` -> `tab 3`), and only runs commands registered in `automation_bot.py`.
4. **Screen Reading & Coordinate Calculation (`automation_bot.py`)**:
   - When you say things like **`click readme`** or **`find submit`**, Karvis takes a DPI-aware screenshot, passes it to **Tesseract OCR**, locates matching words on screen, calculates the center `(x, y)` coordinates, and moves/clicks the mouse automatically.

---

## Project Structure

```text
karvis/
├── main.py             # Main entry point (pick Whisper, Google, or Text mode)
├── voice_bot.py        # Audio capture, Whisper & Google STT, filler/command parser
├── automation_bot.py   # Tesseract OCR coordinate finder + PyAutoGUI mouse/keyboard actions
├── hotkey.py           # Global hotkey listener (Ctrl+Shift+R | F8 | Scroll Lock)
├── requirements.txt    # Python dependencies
├── .gitignore          # Ignores logs, audio clips, debug screenshots, __pycache__
└── README.md           # Project guide
```

---

## Setup Instructions (Windows)

### 1. Install Python (3.10+)
Make sure Python is installed and added to `PATH`.

### 2. Install Tesseract OCR (Required for `click <text>`, `find <text>`, `wait for <text>`)
1. Download the Windows installer from [UB-Mannheim Tesseract](https://github.com/UB-Mannheim/tesseract/wiki).
2. Install it to the default folder:
   `C:\Program Files\Tesseract-OCR\tesseract.exe`
   *(Karvis auto-detects `PATH` and standard `Program Files` locations, or you can set the `TESSERACT_PATH` environment variable.)*

### 3. Install Python Packages
Open a terminal inside the `karvis/` folder and run:

```bash
pip install -r requirements.txt
```

> **Note:** Karvis uses `sounddevice` for microphone capture for **both** Whisper and Google, so you do **not** need to install `PyAudio`.

---

## Running Karvis

### Interactive Launcher (Easiest)
```bash
python main.py
```
You will get a simple menu to choose:
1. **Whisper** (offline, hands-free) — *Recommended*
2. **Google** (online, hands-free)
3. **Whisper** (offline, hotkey trigger)
4. **Google** (online, hotkey trigger)
5. **Text mode** (type commands in terminal, no microphone needed)

### Direct CLI Flags
```bash
# Hands-free with Whisper (offline)
python main.py --engine whisper

# Hands-free with Google Speech Recognition (online)
python main.py --engine google

# Hotkey mode (Ctrl+Shift+R, F8, or Scroll Lock)
python main.py --engine whisper --hotkey
python main.py --engine google --hotkey

# Require a wake word before every command (e.g. "karvis open chrome")
python main.py --engine whisper --wake karvis

# Use a different Whisper model size (tiny, base, small) or Google language (en-US, en-IN, hi-IN)
python main.py --engine whisper --model tiny
python main.py --engine google --lang en-US

# Save spoken audio clips to audio_log/ for debugging
python main.py --engine whisper --save-audio

# Type commands manually without a mic
python main.py --engine text
```

---

## Voice Command Cheat Sheet

| Category | Say this | What Karvis does |
|---|---|---|
| **Screen Click (OCR)** | `click <text>` / `double click <text>` / `right click <text>` | Finds `<text>` on screen via Tesseract & clicks its center |
| **Multiple Matches** | `click readme #2` | Clicks the 2nd occurrence on screen |
| **Mouse Cursor** | `find <text>` / `click` / `double click` / `right click` | Moves to `<text>` or clicks at current cursor |
| **Scrolling** | `scroll down` / `scroll up` | Scrolls one full screen |
| **Waiting** | `wait for <text>` / `wait 3` | Waits for text to appear on screen (or waits N seconds) |
| **Typing & Keys** | `write <text>` / `press enter` / `control plus f` | Types text or presses key combinations |
| **Editing** | `copy` / `paste` / `cut` / `select all` / `undo` / `redo` / `save` | Standard shortcut keys |
| **Browser** | `open github` / `open youtube` / `open <site.com>` | Opens site in default browser |
| **Tabs** | `new tab` / `close tab` / `next tab` / `previous tab` / `tab 3` | Switches or manages browser tabs |
| **Apps & Windows** | `open chrome` / `open whatsapp` / `open desktop` / `switch window` / `minimize` / `close window` | Launches apps via Start search or manages windows |
| **Voice Control** | `stop listening` / `start listening` | Pauses/resumes hands-free command execution |

> **Emergency Stop (Failsafe):** Slam your mouse cursor into **any corner of the screen** at any time to immediately abort `PyAutoGUI`. Press **`Ctrl + C`** in the terminal to exit Karvis.

---

## Whisper vs Google — Which Should I Use?

| Feature | Whisper (`--engine whisper`) | Google (`--engine google`) |
|---|---|---|
| **Internet needed?** | No (after first model download) | Yes |
| **Startup time** | ~5–60s (loads local model) | Instant |
| **Privacy** | Audio stays on your PC | Audio sent to Google STT |
| **Noise filtering** | Very strong (confidence & no-speech checks) | Relies on mic calibration + parser |

---

## Logs & Customization

- Every recognized phrase and executed command is logged to `voice_log.csv`.
- To customize website shortcuts or your GitHub username for `open repo <name>`, edit `SITES` / `GITHUB_USER` in `automation_bot.py` (or set `KARVIS_GITHUB_USER`).
- To change hotkeys, edit `hotkey.py`.

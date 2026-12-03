"""
Karvis Voice Engine.

Captures audio from your microphone, transcribes it using either:
  - Whisper (faster-whisper, offline)
  - Google Speech Recognition (SpeechRecognition, online)

Filters out filler words and background noise, converts spoken shortcuts
into bot commands, and executes them through automation_bot.py (Tesseract OCR + PyAutoGUI).
"""
import collections
import csv
import difflib
import os
import queue
import re
import threading
import time
import wave

import numpy as np
import sounddevice as sd

import automation_bot as bot
import hotkey

# ===================== SETTINGS =====================
DEFAULT_ENGINE = "whisper"     # "whisper" (offline) or "google" (online)
WHISPER_MODEL = "base"         # "tiny" (fastest), "base" (balanced), "small" (most accurate)
WHISPER_LANGUAGE = "en"        # "en", "hi", or None = auto-detect
GOOGLE_LANGUAGE = "en-IN"      # "en-IN", "en-US", "hi-IN"
WAKE_WORD = ""                 # "" = off; or e.g. "karvis" -> say "karvis open chrome"
SAVE_AUDIO = False             # True = save spoken clips as .wav in 'audio_log/'

# Noise / speech segmentation
MAX_NO_SPEECH = 0.6            # Whisper no-speech probability cutoff
MIN_LOGPROB = -1.2             # Whisper confidence cutoff
THRESHOLD = None               # None = auto-calibrated from room noise; or float like 0.01
SENSITIVITY = 4.0              # auto threshold = room noise * SENSITIVITY
MIN_THRESHOLD = 0.008
END_SILENCE = 0.8              # seconds of quiet that ends a phrase
MIN_SECONDS = 0.35             # ignore shorter sounds
MAX_SECONDS = 10               # max phrase duration
COOLDOWN = 0.8                 # seconds mic is muted after executing an action
# ====================================================

SAMPLE_RATE = 16000
BLOCK = 480                    # 30 ms per block
BLOCK_SEC = BLOCK / SAMPLE_RATE
START_BLOCKS = 3
END_BLOCKS = int(END_SILENCE / BLOCK_SEC)
PRE_BLOCKS = 10
MAX_BLOCKS = int(MAX_SECONDS / BLOCK_SEC)

HERE = os.path.dirname(os.path.abspath(__file__))
LOG_PATH = os.path.join(HERE, "voice_log.csv")
AUDIO_DIR = os.path.join(HERE, "audio_log")

PROMPT = (
    "control f, control c, control v, scroll down, scroll up, open whatsapp, "
    "open chrome, new tab, next tab, press enter, write, click"
)

# ---------------------------------------------------------------
# Text filtering / command normalization tables
# ---------------------------------------------------------------
FILLERS = {
    "uh", "uhh", "uhhh", "um", "umm", "ummm", "eh", "ehh", "er", "erm", "hmm", "hm",
    "hmmm", "mm", "mmm", "mhm", "oh", "ooh", "ohh", "ah", "aah", "ahh", "huh", "hah",
    "ha", "haha", "ugh", "uhm", "aw", "aww", "eww", "wow",
}
HALLUCINATIONS = {
    "thank you", "thanks", "thanks for watching", "thank you for watching", "you",
    "bye", "bye bye", "okay", "ok", "so", "the", "and", "yeah", "yes", "no", "hello",
    "subscribe", "please subscribe", "i", "a",
}
ALIASES = {
    "what's app": "whatsapp", "whats app": "whatsapp", "what is app": "whatsapp",
    "whatsup": "whatsapp", "power point": "powerpoint", "anti gravity": "antigravity",
    "google chrome": "chrome", "microsoft word": "word", "ms word": "word",
    "gate up": "github", "get hub": "github", "git hub": "github",
}
SYNONYMS = {
    "go to next tab": "next tab", "go to previous tab": "previous tab",
    "go to last tab": "previous tab", "switch to next tab": "next tab",
    "show desktop": "open desktop", "go to desktop": "open desktop",
    "page down": "scroll down", "page up": "scroll up",
    "stop": "stop listening", "sleep": "stop listening",
    "pause listening": "stop listening", "go to sleep": "stop listening",
    "resume listening": "start listening", "wake up": "start listening",
}
VOICE_CONTROLS = ("stop listening", "start listening")
KNOWN = [
    "scroll down", "scroll up", "new tab", "close tab", "next tab", "previous tab",
    "copy", "paste", "cut", "select all", "undo", "redo", "save", "refresh",
    "go back", "go forward", "open desktop", "switch window", "minimize",
    "close window", "click", "double click", "right click", "press enter", "send",
]
NUMBERS = {
    "zero": "0", "one": "1", "two": "2", "three": "3", "four": "4", "five": "5",
    "six": "6", "seven": "7", "eight": "8", "nine": "9", "ten": "10",
}
MODS = {
    "control": "ctrl", "ctrl": "ctrl", "alt": "alt", "shift": "shift",
    "windows": "win", "window": "win", "win": "win",
}
LETTER_SOUNDS = {
    "eff": "f", "ef": "f", "see": "c", "sea": "c", "cee": "c", "vee": "v",
    "zed": "z", "zee": "z", "tea": "t", "bee": "b", "dee": "d", "pee": "p",
    "ess": "s", "ay": "a", "kay": "k",
}
KEY_NAMES = {
    "enter": "enter", "return": "enter", "escape": "esc", "esc": "esc",
    "tab": "tab", "space": "space", "backspace": "backspace",
    "delete": "delete", "up": "up", "down": "down", "left": "left",
    "right": "right", "home": "home", "end": "end",
    "page up": "pageup", "page down": "pagedown",
}
FREE_TEXT_VERBS = ("write ", "type ", "search for ", "enter text ")


def parse_keys(t):
    """Convert spoken shortcuts like 'control plus f' into 'press ctrl+f'."""
    t = re.sub(r"^(?:press|hit|push)\s+", "", t)
    words = [w for w in t.replace("+", " ").replace("-", " ").split() if w != "plus"]
    mods = []
    i = 0
    while i < len(words) and words[i] in MODS:
        mods.append(MODS[words[i]])
        i += 1
    rest = " ".join(words[i:])
    if not mods or not rest:
        return None
    if rest in KEY_NAMES:
        key = KEY_NAMES[rest]
    elif re.fullmatch(r"f\s?\d{1,2}", rest):
        key = rest.replace(" ", "")
    elif re.fullmatch(r"f (?:%s)" % "|".join(NUMBERS), rest):
        key = "f" + NUMBERS[rest.split()[1]]
    elif rest in LETTER_SOUNDS:
        key = LETTER_SOUNDS[rest]
    elif rest in NUMBERS:
        key = NUMBERS[rest]
    elif re.fullmatch(r"[a-z0-9]", rest):
        key = rest
    else:
        return None
    return "press " + "+".join(mods + [key])


def is_command(t):
    """Return True if `t` matches a registered command in automation_bot."""
    n = bot.normalize(t)
    return any(p.fullmatch(n) for p, _ in bot.COMMANDS)


def understand(raw, wake_word=WAKE_WORD):
    """Parse raw speech text into `(command, reason)`. Returns `(None, reason)` if ignored."""
    t = raw.lower()
    t = re.sub(r"[\[\(\*].*?[\]\)\*]", " ", t)
    t = re.sub(r"[^a-z0-9+#\-' ]", " ", t)
    words = [w for w in t.split() if w not in FILLERS]
    if not words:
        return None, "only filler / noise"
    t = " ".join(words)
    if t in HALLUCINATIONS:
        return None, "noise phrase"

    if wake_word:
        w = wake_word.lower()
        first = words[0]
        if first == w or difflib.SequenceMatcher(None, first, w).ratio() >= 0.8:
            t = " ".join(words[1:])
            if not t:
                return None, "wake word only"
        else:
            return None, f"no wake word '{wake_word}'"

    t = re.sub(
        r"^(?:(?:okay|ok|so|and|then|now|hey|please|just|can you|could you|will you)\s+)+",
        "",
        t,
    )
    t = re.sub(r"\s+please$", "", t)
    if not t:
        return None, "nothing after filler"

    free_text = t.startswith(FREE_TEXT_VERBS)
    if not free_text:
        for spoken, fixed in ALIASES.items():
            t = t.replace(spoken, fixed)
        t = " ".join(
            NUMBERS.get(w, w) if re.fullmatch(r"|".join(NUMBERS), w) and len(t.split()) > 1 else w
            for w in t.split()
        )
        t = " ".join(w for w in t.split() if w != "the")
        t = SYNONYMS.get(t, t)
        keys = parse_keys(t)
        if keys:
            t = keys
        t = re.sub(r"^go to (next|previous|last) tab$", r"\1 tab", t)
        t = re.sub(r"^(?:open )?tab (\d+)$", r"tab \1", t)

    if t in VOICE_CONTROLS:
        return t, ""
    if not is_command(t) and not free_text:
        close = difflib.get_close_matches(t, KNOWN + list(VOICE_CONTROLS), n=1, cutoff=0.8)
        if close:
            t = close[0]
    if t in VOICE_CONTROLS or is_command(t):
        return t, ""
    return None, "not a known command"


# ---------------------------------------------------------------
# Audio segmentation & WAV helper
# ---------------------------------------------------------------
class Segmenter:
    """Splits a live microphone stream into discrete spoken phrases using RMS energy."""

    def __init__(self, threshold):
        self.thr = threshold
        self.reset()

    def reset(self):
        self.pre = collections.deque(maxlen=PRE_BLOCKS)
        self.buf = []
        self.active = False
        self.loud = 0
        self.quiet = 0

    def feed(self, block):
        rms = float(np.sqrt(np.mean(block ** 2)))
        if not self.active:
            self.pre.append(block)
            if rms > self.thr:
                self.loud += 1
                if self.loud >= START_BLOCKS:
                    self.active = True
                    self.buf = list(self.pre)
                    self.quiet = 0
            else:
                self.loud = 0
            return None
        self.buf.append(block)
        self.quiet = self.quiet + 1 if rms < self.thr else 0
        if self.quiet >= END_BLOCKS or len(self.buf) >= MAX_BLOCKS:
            audio = np.concatenate(self.buf)
            self.reset()
            if len(audio) >= SAMPLE_RATE * MIN_SECONDS:
                return audio
        return None


def save_wav(path, audio):
    """Save a float32 [-1, 1] mono audio array as a 16-bit 16kHz WAV file."""
    pcm = (np.clip(audio, -1, 1) * 32767).astype(np.int16)
    with wave.open(path, "wb") as f:
        f.setnchannels(1)
        f.setsampwidth(2)
        f.setframerate(SAMPLE_RATE)
        f.writeframes(pcm.tobytes())


# ---------------------------------------------------------------
# Speech-to-Text engine factories
# ---------------------------------------------------------------
def make_whisper(model_size=WHISPER_MODEL, language=WHISPER_LANGUAGE):
    """Load faster-whisper locally and return a `transcribe(audio)` function."""
    print(f"Loading Whisper model '{model_size}' (first run downloads weights, please wait)...")
    from faster_whisper import WhisperModel

    model = WhisperModel(model_size, compute_type="int8")
    print("Whisper ready.")

    def transcribe(audio):
        segments, _ = model.transcribe(
            audio,
            language=language,
            beam_size=1,
            vad_filter=True,
            condition_on_previous_text=False,
            initial_prompt=PROMPT,
        )
        kept = []
        for s in segments:
            if s.no_speech_prob > MAX_NO_SPEECH or s.avg_logprob < MIN_LOGPROB:
                continue
            kept.append(s.text)
        return " ".join(kept).strip()

    return transcribe


def make_google(language=GOOGLE_LANGUAGE):
    """Create an online Google Speech Recognition `transcribe(audio)` function."""
    import speech_recognition as sr

    recognizer = sr.Recognizer()
    print(f"Google Speech Recognition ready (language={language}, internet required).")

    def transcribe(audio):
        pcm = (np.clip(audio, -1, 1) * 32767).astype(np.int16).tobytes()
        data = sr.AudioData(pcm, SAMPLE_RATE, 2)
        try:
            return recognizer.recognize_google(data, language=language)
        except sr.UnknownValueError:
            return ""
        except sr.RequestError as e:
            raise RuntimeError(f"Google API unreachable: {e}") from e

    return transcribe


def create_transcriber(engine, model_size=WHISPER_MODEL, language=None):
    """Build the requested STT transcriber ('whisper' or 'google')."""
    if engine == "whisper":
        return make_whisper(model_size=model_size, language=language or WHISPER_LANGUAGE)
    if engine == "google":
        return make_google(language=language or GOOGLE_LANGUAGE)
    raise ValueError(f"Unknown audio engine '{engine}'. Choose 'whisper' or 'google'.")


# ---------------------------------------------------------------
# Shared command execution & logging
# ---------------------------------------------------------------
class State:
    paused = False
    acting = threading.Event()
    mute_until = 0.0


def _process_audio(n, audio, engine, transcribe, log, lf, wake_word, save_audio):
    stamp = time.strftime("%H:%M:%S")
    t0 = time.time()
    try:
        raw = transcribe(audio)
    except Exception as e:
        print(f"[{stamp}] {engine} error: {e}")
        return
    secs = time.time() - t0

    if save_audio:
        os.makedirs(AUDIO_DIR, exist_ok=True)
        save_wav(os.path.join(AUDIO_DIR, f"{time.strftime('%Y%m%d_%H%M%S')}_{n}.wav"), audio)

    if not raw:
        log.writerow([stamp, engine, "", "", "IGNORED", "no speech detected", f"{secs:.1f}"])
        lf.flush()
        return

    cmd, why = understand(raw, wake_word=wake_word)

    if cmd == "stop listening":
        State.paused = True
        print(f"[{stamp}] \"{raw}\"  ->  PAUSED (say 'start listening' to resume)")
        log.writerow([stamp, engine, raw, cmd, "PAUSED", "", f"{secs:.1f}"])
    elif State.paused:
        if cmd == "start listening":
            State.paused = False
            print(f"[{stamp}] \"{raw}\"  ->  LISTENING AGAIN")
            log.writerow([stamp, engine, raw, cmd, "RESUMED", "", f"{secs:.1f}"])
        else:
            log.writerow([stamp, engine, raw, "", "IGNORED", "paused", f"{secs:.1f}"])
    elif cmd == "start listening":
        print(f"[{stamp}] already listening")
    elif cmd is None:
        print(f"[{stamp}] \"{raw}\"  ->  ignored ({why})")
        log.writerow([stamp, engine, raw, "", "IGNORED", why, f"{secs:.1f}"])
    else:
        print(f"[{stamp}] \"{raw}\"  ->  {cmd}")
        State.acting.set()
        try:
            ok = bot.run_step(cmd)
            result = "RAN" if ok else "FAILED"
        except Exception as e:
            ok, result = False, "ERROR"
            print(f"    error: {type(e).__name__}: {e}")
        finally:
            State.mute_until = time.time() + COOLDOWN
            State.acting.clear()
        print(f"    {'done' if ok else 'FAILED (see message above)'}")
        log.writerow([stamp, engine, raw, cmd, result, "", f"{secs:.1f}"])
    lf.flush()


def worker(jobs, engine, transcribe, wake_word, save_audio):
    new_log = not os.path.exists(LOG_PATH)
    with open(LOG_PATH, "a", newline="", encoding="utf-8-sig") as lf:
        log = csv.writer(lf)
        if new_log:
            log.writerow(["time", "engine", "heard", "command", "result", "note", "stt_sec"])
        while True:
            job = jobs.get()
            if job is None:
                return
            n, audio = job
            _process_audio(n, audio, engine, transcribe, log, lf, wake_word, save_audio)


def _calibrate_threshold(audio_q):
    print("\nStay QUIET for 2 seconds (measuring background noise)...")
    levels = []
    end = time.time() + 2
    while time.time() < end:
        levels.append(float(np.sqrt(np.mean(audio_q.get() ** 2))))
    noise = float(np.median(levels))
    threshold = THRESHOLD if THRESHOLD else max(noise * SENSITIVITY, MIN_THRESHOLD)
    print(f"Background noise {noise:.4f} -> speech threshold {threshold:.4f}")
    return threshold


def _drain_queue(q):
    while not q.empty():
        try:
            q.get_nowait()
        except queue.Empty:
            break


def run_voice_bot(
    engine=DEFAULT_ENGINE,
    mode="handsfree",
    model_size=WHISPER_MODEL,
    language=None,
    wake_word=WAKE_WORD,
    save_audio=SAVE_AUDIO,
):
    """Run Karvis in either 'handsfree' (always-on VAD) or 'hotkey' mode."""
    print("Microphone:", sd.query_devices(kind="input")["name"])
    transcribe = create_transcriber(engine, model_size=model_size, language=language)

    audio_q = queue.Queue()

    def callback(indata, frames, t, status):
        audio_q.put(indata[:, 0].copy())

    jobs = queue.Queue()
    thread = threading.Thread(
        target=worker,
        args=(jobs, engine, transcribe, wake_word, save_audio),
        daemon=True,
    )
    thread.start()

    listener = hotkey.start_listener() if mode == "hotkey" else None

    try:
        with sd.InputStream(samplerate=SAMPLE_RATE, channels=1, dtype="float32",
                            blocksize=BLOCK, callback=callback):
            threshold = _calibrate_threshold(audio_q)
            seg = Segmenter(threshold)
            count = 0

            if mode == "handsfree":
                wake_msg = f" Start each command with '{wake_word}'." if wake_word else ""
                print(f"\nLISTENING ({engine.upper()} hands-free).{wake_msg}")
                print("Say 'stop listening' to pause, 'start listening' to resume. Ctrl+C to quit.\n")
                while True:
                    block = audio_q.get()
                    if State.acting.is_set() or time.time() < State.mute_until:
                        seg.reset()
                        continue
                    audio = seg.feed(block)
                    if audio is not None:
                        count += 1
                        jobs.put((count, audio))
            else:
                print(f"\nREADY ({engine.upper()} hotkey mode).")
                print(f"HOTKEYS: {hotkey.HOTKEY_LABEL}")
                print("Press (or hold) any hotkey, speak one command, and pause/release. Ctrl+C to quit.\n")
                while True:
                    hotkey.wait_for_hotkey()
                    _drain_queue(audio_q)
                    seg.reset()
                    print("Listening - speak now...")

                    # Support both hold-to-talk (release stops capture) and tap-to-talk (silence stops capture).
                    t_start = time.time()
                    buf = []
                    held_long = False
                    while True:
                        block = audio_q.get()
                        buf.append(block)
                        elapsed = time.time() - t_start
                        if hotkey.is_hotkey_held():
                            if elapsed >= 0.4:
                                held_long = True
                        elif held_long:
                            break
                        audio = seg.feed(block)
                        if audio is not None:
                            buf = [audio]
                            break
                        if elapsed >= MAX_SECONDS:
                            break

                    captured = np.concatenate(buf) if len(buf) > 1 else buf[0]
                    if len(captured) < SAMPLE_RATE * MIN_SECONDS:
                        print("  (too short, ignored)")
                        continue
                    count += 1
                    jobs.put((count, captured))
    except KeyboardInterrupt:
        pass
    finally:
        if listener is not None:
            listener.stop()

    print("\nStopping...")
    jobs.put(None)
    thread.join(timeout=60)
    print(f"Log saved: {LOG_PATH}")

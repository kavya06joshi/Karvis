"""
Karvis - Hands-free Desktop Automation via Voice & Tesseract OCR.

Run interactively:
    python main.py

Or launch a mode directly via flags:
    python main.py --engine whisper              # Offline Whisper (hands-free)
    python main.py --engine google               # Online Google STT (hands-free)
    python main.py --engine whisper --hotkey     # Offline Whisper (hotkey trigger)
    python main.py --engine google  --hotkey     # Online Google STT (hotkey trigger)
    python main.py --engine text                 # Keyboard text-step mode (no mic)
"""
import argparse

import automation_bot as bot
import voice_bot


def pick_interactive():
    """Prompt the user to pick an audio engine and trigger mode."""
    print("=" * 56)
    print("  KARVIS - Voice & OCR Desktop Automation")
    print("=" * 56)
    print("Choose how you want to control Karvis:")
    print("  1) Whisper  (offline, hands-free)   [Recommended]")
    print("  2) Google   (online,  hands-free)")
    print("  3) Whisper  (offline, hotkey: Ctrl+Shift+R / F8 / Scroll Lock)")
    print("  4) Google   (online,  hotkey: Ctrl+Shift+R / F8 / Scroll Lock)")
    print("  5) Text     (type commands directly, no microphone)")
    print()

    choices = {
        "": ("whisper", "handsfree"),
        "1": ("whisper", "handsfree"),
        "2": ("google", "handsfree"),
        "3": ("whisper", "hotkey"),
        "4": ("google", "hotkey"),
        "5": ("text", "text"),
    }
    while True:
        ans = input("Enter choice [1-5, default 1]: ").strip()
        if ans in choices:
            return choices[ans]
        print("Invalid choice. Please enter 1, 2, 3, 4, or 5.")


def main():
    parser = argparse.ArgumentParser(
        description="Karvis: Voice-controlled desktop automation using Whisper/Google + Tesseract OCR."
    )
    parser.add_argument(
        "-e", "--engine",
        choices=["whisper", "google", "text"],
        help="Speech engine ('whisper' offline, 'google' online) or 'text' mode.",
    )
    parser.add_argument(
        "--hotkey",
        action="store_true",
        help="Wait for hotkey (Ctrl+Shift+R, F8, or Scroll Lock) instead of hands-free listening.",
    )
    parser.add_argument(
        "--model",
        default=voice_bot.WHISPER_MODEL,
        help=f"Whisper model size: tiny, base, small (default: {voice_bot.WHISPER_MODEL}).",
    )
    parser.add_argument(
        "--lang",
        default=None,
        help="Language code (e.g. 'en' for Whisper, 'en-IN' or 'en-US' for Google).",
    )
    parser.add_argument(
        "--wake",
        default=voice_bot.WAKE_WORD,
        help="Optional wake word required before commands (e.g. --wake karvis).",
    )
    parser.add_argument(
        "--save-audio",
        action="store_true",
        help="Save recorded phrases as .wav files inside audio_log/.",
    )
    args = parser.parse_args()

    if args.engine is None:
        engine, mode = pick_interactive()
    else:
        engine = args.engine
        mode = "hotkey" if args.hotkey else "handsfree"

    if engine == "text":
        bot.main()
    else:
        voice_bot.run_voice_bot(
            engine=engine,
            mode=mode,
            model_size=args.model,
            language=args.lang,
            wake_word=args.wake,
            save_audio=args.save_audio,
        )


if __name__ == "__main__":
    main()

"""
Shared global hotkey listener for Karvis (used in hotkey / push-to-talk mode).

Works on Windows without Administrator privileges via pynput.

PRIMARY  : Ctrl + Shift + R   (hold Ctrl+Shift, press R)
FALLBACK : F8  |  Scroll Lock (press any single key alone)
"""
import threading
from pynput import keyboard as kb

CTRL_KEYS = {kb.Key.ctrl, kb.Key.ctrl_l, kb.Key.ctrl_r}
SHIFT_KEYS = {kb.Key.shift, kb.Key.shift_l, kb.Key.shift_r}
FALLBACK_KEYS = {kb.Key.f8, kb.Key.scroll_lock}

HOTKEY_LABEL = "Ctrl+Shift+R  |  F8  |  Scroll Lock"

_held = set()
_trigger = threading.Event()


def _is_r_key(key):
    """Match 'r'/'R', or Ctrl+R control char '\\x12', or virtual-key 82 on Windows."""
    if getattr(key, "vk", None) == 82:
        return True
    ch = getattr(key, "char", None)
    return ch in ("r", "R", "\x12")


def _combo_active():
    ctrl_held = any(k in _held for k in CTRL_KEYS)
    shift_held = any(k in _held for k in SHIFT_KEYS)
    r_held = any(_is_r_key(k) for k in _held)
    return ctrl_held and shift_held and r_held


def _on_press(key):
    _held.add(key)
    if _combo_active() or key in FALLBACK_KEYS:
        _trigger.set()


def _on_release(key):
    _held.discard(key)
    # Also clear R variants in case modifier release changed reported char
    if _is_r_key(key):
        for k in list(_held):
            if _is_r_key(k):
                _held.discard(k)


def start_listener():
    """Start the background global key listener and return it."""
    listener = kb.Listener(on_press=_on_press, on_release=_on_release)
    listener.daemon = True
    listener.start()
    return listener


def wait_for_hotkey():
    """Block until the primary combo or a fallback key is pressed."""
    _trigger.clear()
    _trigger.wait()


def is_hotkey_held():
    """Return True while the primary combo or any fallback key is held down."""
    return _combo_active() or any(k in _held for k in FALLBACK_KEYS)

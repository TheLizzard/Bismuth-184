"""
Moves Python's garbage collection onto the thread running tkinter.

tkinter's `__del__` methods call into Tk, and an automatic collection runs
  its finalizers in whichever thread tripped the threshold. Tk hands a call
  from another thread to the Tk thread and waits for it, so a collection on a
  worker that frees a Tk object hangs forever if the Tk thread is waiting on
  that worker (`Thread.start()`, `join()`, a lock).

`enable(widget)` turns automatic collection off and instead collects, by the
  same thresholds, from an `after` loop on `widget`'s root. Calls nest:
  automatic collection comes back once `disable()` has been called as many
  times as `enable()`. `with enable(widget):` calls `disable()` on exit.
  Collections only happen while that root's mainloop runs, so such a block
  has to contain it. It assumes a single Tk root on a single thread.
"""
from __future__ import annotations
from collections.abc import Sequence
import tkinter as tk
import gc

INTERVAL_MS:int = 100

_enabled_times:int = 0
_root:tk.Misc|None = None
_after_id:str|None = None
_was_enabled:bool = False


class _Enabled:
    __slots__ = ()

    def __enter__(self) -> None:
        return None

    def __exit__(self, *_:object) -> None:
        disable()


def enable(widget:tk.Misc) -> _Enabled:
    global _enabled_times, _root, _was_enabled
    if _enabled_times:
        assert widget.tk is _root.tk, "tk_thread_gc supports only one Tk root"
        _enabled_times += 1
        return _Enabled()
    _enabled_times = 1
    _root, _was_enabled = widget._root(), gc.isenabled()
    gc.disable()
    _tick()
    return _Enabled()

def disable() -> None:
    global _enabled_times, _root
    assert _enabled_times > 0, "tk_thread_gc.disable() without enable()"
    _enabled_times -= 1
    if _enabled_times: return None
    try:
        _root.after_cancel(_after_id)
    except tk.TclError:
        pass
    _root = None
    if _was_enabled:
        gc.enable()

def _tick() -> None:
    global _after_id
    _after_id = _root.after(INTERVAL_MS, _tick)
    _collect_due()
    if gc.isenabled():
        gc.disable()
        raise RuntimeError("Something re-enabled automatic garbage " \
                           "collection while tk_thread_gc is active")

def _collect_due() -> None:
    counts:Sequence[int] = gc.get_count()
    thresholds:Sequence[int] = gc.get_threshold()
    if not thresholds[0]: return None
    due:list[int] = [generation for generation in range(len(counts))
                     if thresholds[generation] and \
                        (counts[generation] > thresholds[generation])]
    if due:
        gc.collect(max(due))

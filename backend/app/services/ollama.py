"""Opens Ollama for who asked for it in the settings (`ollama_start`), with no window, and closes the one it opened.

An Ollama that is already open is used as it is and never closed. Ours has to go with the program also when the window of the server is
closed and nothing here runs any more, and with it the processes that hold the models, or the memory of the card would stay taken: in
Windows all of them are in a job, which the system ends when the program does.
"""

import logging
import os
import shutil
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

import httpx

log = logging.getLogger(__name__)
OPENS_IN = 60  # seconds

_lock = threading.Lock()
_closing = threading.Event()
_child: Optional[subprocess.Popen] = None
_job: Any = None


def command() -> List[str]:
    """How to open it; empty when it is not installed."""
    usual = Path(os.environ.get("LOCALAPPDATA", ""), "Programs", "Ollama", "ollama.exe")  # where its installer puts it
    found = shutil.which("ollama") or (str(usual) if usual.is_file() else "")
    return [found, "serve"] if found else []


def _environment(base: str) -> Dict[str, str]:
    """What it is opened with: its own variables, as the folder of the models, are read again, as the window of the server may be older than them."""
    kept: Dict[str, str] = {}
    if sys.platform == "win32":
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as key:
            for i in range(winreg.QueryInfoKey(key)[1]):
                name, value, _ = winreg.EnumValue(key, i)
                if name.upper().startswith("OLLAMA_"):
                    kept[name.upper()] = os.path.expandvars(str(value))
    return {**kept, **os.environ, "OLLAMA_HOST": base.removeprefix("http://")}


def _answers(base: str) -> bool:
    try:
        return httpx.get(f"{base}/api/version", timeout=2, trust_env=False).status_code == 200
    except httpx.HTTPError:
        return False


def open_at(base: str) -> bool:
    """Opens it at this address, if it is not open, and waits until it answers. Says whether it does."""
    global _child, _job
    with _lock:
        if _answers(base):
            return True
        if _closing.is_set():
            return False
        if not _child or _child.poll() is not None:
            if not (how := command()):
                log.warning("ollama is not installed")
                return False
            try:
                _child = subprocess.Popen(
                    how, env=_environment(base), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), start_new_session=sys.platform != "win32",
                )
                _job = _tie(_child) if sys.platform == "win32" else None
            except OSError:
                log.exception("ollama did not open")
                return False
        until = time.monotonic() + OPENS_IN
        while time.monotonic() < until and _child.poll() is None and not _closing.wait(0.3):
            if _answers(base):
                return True
        return _answers(base)  # another one may have taken the address first


def stop() -> None:
    """When the program closes: ends the one opened here, and the models it has open."""
    global _child, _job
    _closing.set()
    with _lock:
        if _child and _child.poll() is None:
            if _job:
                _kernel().TerminateJobObject(_job, 0)
            elif sys.platform == "win32":
                _child.terminate()
            else:
                os.killpg(_child.pid, signal.SIGTERM)
            _child.wait(10)
        if _job:
            _kernel().CloseHandle(_job)
        _child = _job = None


# --------------------------------------------------------------------------- Windows


def _kernel() -> Any:
    import ctypes
    from ctypes import wintypes as w

    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateJobObjectW.restype, k.CreateJobObjectW.argtypes = w.HANDLE, [ctypes.c_void_p, w.LPCWSTR]
    k.SetInformationJobObject.argtypes = [w.HANDLE, ctypes.c_int, ctypes.c_void_p, w.DWORD]
    k.AssignProcessToJobObject.argtypes = [w.HANDLE, w.HANDLE]
    k.TerminateJobObject.argtypes = [w.HANDLE, w.UINT]
    k.CloseHandle.argtypes = [w.HANDLE]
    return k


def _tie(child: subprocess.Popen) -> Any:
    """Puts a process, and those it starts, in a job that ends when our handle to it is closed, by us or by the end of the program."""
    import ctypes
    from ctypes import wintypes as w

    class Limits(ctypes.Structure):  # JOBOBJECT_EXTENDED_LIMIT_INFORMATION
        _fields_ = [
            ("times", ctypes.c_int64 * 2), ("flags", w.DWORD), ("sizes", ctypes.c_size_t * 2), ("processes", w.DWORD), ("affinity", ctypes.c_size_t),
            ("priority", w.DWORD), ("scheduling", w.DWORD), ("io", ctypes.c_uint64 * 6), ("memory", ctypes.c_size_t * 4),
        ]

    k = _kernel()
    job = k.CreateJobObjectW(None, None)
    limits = Limits(flags=0x2000)  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    if job and k.SetInformationJobObject(job, 9, ctypes.byref(limits), ctypes.sizeof(limits)) and k.AssignProcessToJobObject(job, int(child._handle)):
        return job
    log.warning("ollama is not tied to the program: error %s", ctypes.get_last_error())
    if job:
        k.CloseHandle(job)
    return None

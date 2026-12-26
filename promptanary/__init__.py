"""Promptanary. Importing this first makes CUDA safe to use under WSL."""
import ctypes
import logging
import os
from pathlib import Path

# Transformers would otherwise fetch compiled add-ons from Hugging Face while loading a model.
os.environ.setdefault("USE_HUB_KERNELS", "NO")


def _use_windows_driver() -> None:
    """Under WSL the GPU driver comes from Windows. If Ubuntu's own NVIDIA packages are
    installed too, recent PyTorch builds load their JIT compiler instead, and the mismatch
    crashes Python. Whichever copy is loaded first wins, so load the Windows one."""
    copies = Path("/usr/lib/wsl/drivers").glob("*/libnvidia-ptxjitcompiler.so.1")
    if newest := max(copies, key=lambda p: p.stat().st_mtime, default=None):
        try:
            ctypes.CDLL(str(newest), mode=ctypes.RTLD_GLOBAL)
        except OSError as error:
            logging.getLogger(__name__).warning("Couldn't load the Windows GPU driver files: %s", error)


_use_windows_driver()

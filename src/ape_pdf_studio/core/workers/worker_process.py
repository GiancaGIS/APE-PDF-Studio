"""Worker commands for development Python and the standalone Windows bundle."""
from __future__ import annotations

from pathlib import Path
import sys

SCRIPT_WORKERS = {
    "security": "security_worker.py",
    "vector": "vector_worker.py",
    "shell": "shell_worker.py",
    "form_detect": "form_detect_worker.py",
    "rpc": "rpc_worker.py",
}
MODULE_WORKERS = {
    "docx": "ape_pdf_studio.core.documents.docx_export",
    "compress": "ape_pdf_studio.core.documents.pdf_compression",
    "ocr": "ape_pdf_studio.core.documents.ocr",
}


def worker_command(kind: str, *arguments: str) -> list[str]:
    if kind not in SCRIPT_WORKERS and kind not in MODULE_WORKERS:
        raise ValueError(f"Unknown worker: {kind}")
    if getattr(sys, "frozen", False):
        if sys.platform != "win32":
            # The Unix bundle shares one bootloader. The worker branch runs
            # before importing the GUI and keeps its standard streams.
            return [sys.executable, "--ape-worker", kind, *map(str, arguments)]
        # The console helper provides real pipes even though the GUI is windowed.
        executable = Path(sys.executable).with_name("APEPDFWorker.exe")
        return [str(executable), kind, *map(str, arguments)]
    executable = Path(sys.executable)
    if executable.name.lower() == "pythonw.exe":
        executable = executable.with_name("python.exe")
    if kind in SCRIPT_WORKERS:
        script = Path(__file__).with_name(SCRIPT_WORKERS[kind])
        return [str(executable), "-I", str(script), *map(str, arguments)]
    return [str(executable), "-I", "-u", "-m", MODULE_WORKERS[kind], *map(str, arguments)]

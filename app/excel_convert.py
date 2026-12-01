"""Convert Excel workbooks to PDF with Microsoft Excel, one at a time and with a time limit."""
import os
import signal
import subprocess
import sys
import threading
import time

EXCEL_EXTENSIONS = {".xlsx", ".xlsm", ".xls"}
TIMEOUT_SECONDS = 120

_WORKER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "excel_worker.py")
_LOCK = threading.Lock()  # Excel automation is not reliable when several conversions run at once


class ExcelConversionError(Exception):
    """The workbook could not be converted; the message is safe to show to the user."""


def _is_excel(pid):
    """True if process `pid` is running and is EXCEL.EXE (so an unrelated process is never stopped)."""
    result = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/FO", "CSV", "/NH"],
                            capture_output=True, text=True,
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    return result.stdout.strip().lower().startswith('"excel.exe"')


def _stop_excel(pidfile, grace_seconds=0):
    """Make sure the Excel started for this conversion has exited; stop it if it is still running."""
    try:
        with open(pidfile) as fh:
            pid = int(fh.read().strip())
    except (OSError, ValueError):
        return
    deadline = time.monotonic() + grace_seconds
    while _is_excel(pid):
        if time.monotonic() >= deadline:
            try:
                os.kill(pid, signal.SIGTERM)  # TerminateProcess on Windows
            except OSError:
                pass
            return
        time.sleep(0.5)


def excel_to_pdf(src, dst, timeout=TIMEOUT_SECONDS):
    """Write a PDF of every visible sheet in the workbook at src to dst, using its print settings."""
    if sys.platform != "win32":
        raise ExcelConversionError("Excel files can only be converted on a Windows server with Microsoft Excel.")
    pidfile = dst + ".pid"
    with _LOCK:
        proc = subprocess.Popen(
            [sys.executable, _WORKER, src, dst, pidfile],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        try:
            _, err = proc.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.communicate()
            _stop_excel(pidfile)
            raise ExcelConversionError(f"Excel did not finish converting the file within {timeout} seconds.")
        else:
            _stop_excel(pidfile, grace_seconds=10)  # normally Excel has already quit
        finally:
            try:
                os.remove(pidfile)
            except OSError:
                pass

    if proc.returncode != 0:
        lines = [line for line in err.decode(errors="replace").splitlines() if line.strip()]
        raise ExcelConversionError(lines[-1].strip() if lines else "Excel could not convert the file.")
    if not os.path.isfile(dst) or os.path.getsize(dst) == 0:
        raise ExcelConversionError("Excel did not produce a PDF for this workbook.")

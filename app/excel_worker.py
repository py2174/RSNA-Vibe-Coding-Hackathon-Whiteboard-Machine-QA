"""
Helper run by app/excel_convert.py in its own process: open a workbook in a hidden,
separate copy of Microsoft Excel and save it as PDF (like File > Print > Entire workbook).

Usage: python excel_worker.py SOURCE DEST PIDFILE
Exit code 0 on success; otherwise a readable message is written to stderr.
"""
import sys
import time

# Excel refuses commands while it is busy (starting up, loading add-ins, recalculating).
# These errors mean "try again shortly", so calls that get them are retried.
_BUSY_ERRORS = {
    -2147418111,  # RPC_E_CALL_REJECTED: "Call was rejected by callee"
    -2147417846,  # RPC_E_SERVERCALL_RETRYLATER
}
BUSY_WAIT_SECONDS = 60


def com_retry(func, wait=BUSY_WAIT_SECONDS):
    """Call func(); if Excel says it is busy, keep retrying for up to `wait` seconds."""
    import pywintypes

    deadline = time.monotonic() + wait
    while True:
        try:
            return func()
        except pywintypes.com_error as exc:
            if exc.hresult in _BUSY_ERRORS and time.monotonic() < deadline:
                time.sleep(0.25)
                continue
            raise


def fail(message):
    sys.stderr.write(message + "\n")
    sys.exit(2)


def com_text(exc):
    try:
        if exc.hresult in _BUSY_ERRORS:
            return "Excel stayed busy (it may be showing a message box; open Excel on the server once to clear it)"
        return str(exc.excepinfo[2] or exc.strerror)
    except (AttributeError, IndexError, TypeError):
        return str(exc)


def main(src, dst, pidfile):
    try:
        import pythoncom
        import pywintypes
        import win32com.client
        import win32process
    except ImportError:
        fail("Excel conversion needs the pywin32 package on the server.")

    pythoncom.CoInitialize()
    excel = workbook = None
    try:
        try:
            # DispatchEx starts a new Excel, so a workbook someone has open on this PC is never touched.
            excel = win32com.client.DispatchEx("Excel.Application")
        except pywintypes.com_error:
            fail("Microsoft Excel is not available on the server.")
        try:
            _, pid = win32process.GetWindowThreadProcessId(com_retry(lambda: excel.Hwnd))
            with open(pidfile, "w") as fh:
                fh.write(str(pid))  # lets the caller stop Excel if it hangs
        except Exception:
            pass

        try:
            for name, value in (("Visible", False), ("DisplayAlerts", False), ("ScreenUpdating", False),
                                ("AskToUpdateLinks", False),
                                ("AutomationSecurity", 3)):  # 3 = never run macros in uploaded files
                com_retry(lambda: setattr(excel, name, value))
        except pywintypes.com_error as exc:
            fail("Excel could not be prepared: " + com_text(exc))

        try:
            workbook = com_retry(lambda: excel.Workbooks.Open(
                src, UpdateLinks=0, ReadOnly=True,
                Password="no-password", WriteResPassword="no-password",  # fail instead of asking for a password
                IgnoreReadOnlyRecommended=True, Notify=False, AddToMru=False,
            ))
        except pywintypes.com_error as exc:
            text = com_text(exc)
            if "password" in text.lower():
                fail("This workbook is password protected and cannot be converted.")
            fail("Excel could not open the file: " + text)

        try:
            com_retry(lambda: workbook.ExportAsFixedFormat(
                Type=0, Filename=dst, Quality=0, IncludeDocProperties=True,  # 0 = PDF
                IgnorePrintAreas=False, OpenAfterPublish=False))
        except pywintypes.com_error as exc:
            fail("Excel could not save the workbook as PDF (is it empty?): " + com_text(exc))
    finally:
        if workbook is not None:
            try:
                com_retry(lambda: workbook.Close(SaveChanges=False), wait=15)
            except Exception:
                pass
        if excel is not None:
            try:
                com_retry(lambda: excel.Quit(), wait=15)
            except Exception:
                pass
        pythoncom.CoUninitialize()


if __name__ == "__main__":
    if len(sys.argv) != 4:
        fail("usage: excel_worker.py SOURCE DEST PIDFILE")
    main(*sys.argv[1:])

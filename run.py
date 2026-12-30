"""Start the faculty affairs system on this PC and open it in the browser.

Runs fully offline. Data lives in %PROGRAMDATA%\\FacultyAffairs\\data on Windows.
The system has no sign-in, so it only listens on this PC (127.0.0.1).
PCs share data through the «مشاركة البيانات» page (synced automatically every few minutes).
"""
import os
import socket
import sys
import threading
import time
import webbrowser

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

HOST = os.environ.get("FACULTY_HOST", "127.0.0.1")
PORT = int(os.environ.get("FACULTY_PORT", "8765"))
URL = f"http://127.0.0.1:{PORT}/"


def port_in_use():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.5)
        return s.connect_ex(("127.0.0.1", PORT)) == 0


def open_browser_later():
    time.sleep(1.5)
    webbrowser.open(URL)


def main():
    if port_in_use():
        # Already running (e.g. second double-click): just open the page.
        webbrowser.open(URL)
        return

    import django
    django.setup()
    from django.conf import settings
    from django.core.management import call_command

    log = open(settings.LOG_DIR / "server.log", "a", encoding="utf-8")
    if sys.stdout is None:  # windowed build
        sys.stdout = sys.stderr = log

    call_command("migrate", interactive=False, verbosity=0)

    from waitress import serve
    from config.wsgi import application

    print("=" * 60)
    print("  منظومة مكتب شؤون أعضاء هيئة التدريس")
    print(f"  تعمل الآن على: {URL}")
    print(f"  مجلد البيانات: {settings.DATA_DIR}")
    print("  لا تغلق هذه النافذة أثناء استخدام المنظومة.")
    print("=" * 60)
    if "--no-browser" not in sys.argv:
        threading.Thread(target=open_browser_later, daemon=True).start()
    from core.sync import start_auto_sync
    start_auto_sync()
    serve(application, host=HOST, port=PORT, threads=8, _quiet=True)


if __name__ == "__main__":
    main()

"""PDFPratik kaynak koddan açık mı? Açıksa 1 ile çıkar (kurulum_yap.bat kullanır)."""
import os
import sys

try:
    import psutil
except ImportError:
    sys.exit(0)
for p in psutil.process_iter(["cmdline", "name"]):
    if (p.info["name"] or "").lower().startswith("pythonw") and any(os.path.basename(a) == "main.py" for a in p.info["cmdline"] or ()):
        sys.exit(1)

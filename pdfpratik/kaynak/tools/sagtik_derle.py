"""Store surumunun sag tik kitapligini derler: python tools/sagtik_derle.py   (once: pip install ziglang)"""
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent / "kurulum" / "magaza" / "sagtik"
if __name__ == "__main__":
    subprocess.run([sys.executable, "-m", "ziglang", "c++", "-target", "x86_64-windows-gnu", "-shared", "-O2", "-s", "-std=c++17",
                    "-fno-exceptions", "-fno-rtti", "-DUNICODE", "-D_UNICODE", "-D_WIN32_WINNT=0x0A00", str(HERE / "sagtik.cpp"),
                    "-o", str(HERE / "pdfpratik_sagtik.dll"), "-lole32", "-lshell32", "-lshlwapi", "-luuid", "-ladvapi32", "-luser32"],
                   check=True)
    for extra in ("pdfpratik_sagtik.pdb", "sagtik.lib", "pdfpratik_sagtik.lib"):
        (HERE / extra).unlink(missing_ok=True)
    print((HERE / "pdfpratik_sagtik.dll").stat().st_size // 1024, "KB")

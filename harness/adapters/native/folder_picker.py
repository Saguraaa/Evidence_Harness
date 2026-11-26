import asyncio
import subprocess
import sys
from pathlib import Path


class NativeFolderPicker:
    async def pick(self) -> Path | None:
        return await asyncio.to_thread(self._pick)

    def _pick(self) -> Path | None:
        result = subprocess.run(
            [
                sys.executable,
                "-c",
                "from tkinter import Tk, filedialog; r=Tk(); r.withdraw(); r.attributes('-topmost',True); print(filedialog.askdirectory(parent=r))",
            ],
            check=False,
            capture_output=True,
            encoding="utf-8",
            env={**__import__("os").environ, "PYTHONIOENCODING": "utf-8"},
        )
        if result.returncode and sys.platform == "win32":
            result = subprocess.run(
                [
                    "powershell",
                    "-NoProfile",
                    "-STA",
                    "-Command",
                    "[Console]::OutputEncoding=[Text.Encoding]::UTF8; Add-Type -AssemblyName System.Windows.Forms; $f=New-Object Windows.Forms.FolderBrowserDialog; if($f.ShowDialog() -eq 'OK'){$f.SelectedPath}",
                ],
                capture_output=True,
                encoding="utf-8",
                check=True,
            )
        elif result.returncode:
            raise RuntimeError("无法打开目录选择器")
        path = result.stdout.strip()
        return Path(path) if path else None


class FixedFolderPicker:
    def __init__(self, path: Path) -> None:
        self.path = path

    async def pick(self) -> Path:
        return self.path

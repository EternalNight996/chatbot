"""在 ConPTY 里跑 Lagrange.OneBot，把输出落盘。

Lagrange 的单文件版在无控制台句柄时会崩（Console.BufferWidth 抛 IOException），
所以给它一个伪终端；同时把屏幕输出和 qrcode.png 都留下来。
"""
from __future__ import annotations

import os
import threading
import time

import winpty

DIR = r"F:\MyApp\eternal\chatbot\.tools\lagrange\Lagrange.OneBot\bin\Release\net9.0\win-x64\publish"
LOG = r"F:\MyApp\eternal\chatbot\data\lagrange.log"
EXE = os.path.join(DIR, "Lagrange.OneBot.exe")


def main() -> None:
    env = dict(os.environ)
    env["DOTNET_BUNDLE_EXTRACT_BASE_DIR"] = r"F:\MyApp\eternal\chatbot\.tools\dotnet-extract"
    env["TERM"] = "xterm-256color"
    proc = winpty.PtyProcess.spawn(EXE, cwd=DIR, env=env, dimensions=(50, 120))
    with open(LOG, "w", encoding="utf-8", buffering=1) as log:
        log.write(f"[keeper] spawned pid={proc.pid}\n")

        def reader() -> None:
            while True:
                try:
                    chunk = proc.read(4096)
                except EOFError:
                    log.write("[keeper] eof\n")
                    return
                except Exception as exc:  # pragma: no cover
                    log.write(f"[keeper] read error: {exc!r}\n")
                    return
                if not chunk:
                    return
                log.write(chunk)

        threading.Thread(target=reader, daemon=True).start()
        while proc.isalive():
            time.sleep(0.5)
        log.write(f"[keeper] exited code={proc.exitstatus}\n")


if __name__ == "__main__":
    main()

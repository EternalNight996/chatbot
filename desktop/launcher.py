"""桌面端 sidecar 入口：PyInstaller 打包后等价于 python -m ccp。"""
from ccp.__main__ import main

if __name__ == "__main__":
    main()

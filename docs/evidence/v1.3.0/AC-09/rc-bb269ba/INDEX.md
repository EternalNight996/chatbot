# AC-09 全量 pytest 冻结字节复跑 — `bb269ba`

| 项 | 值 |
|---|---|
| 日期 | 2026-11-23 05:00–05:01（中国时间 UTC+8） |
| 冻结提交 | `bb269baef390a04bb6d364490dbc7c497e940bef` |
| 源码字节 | `git archive bb269ba` → `.pytest_tmp\rc-bb269ba.tar`；SHA256 `762fddc3…b575906a` |
| 运行目录 | `.pytest_tmp\rc-bb269ba-src` |
| 关键环境 | `PYTHONPATH=<archive>\src`；`ccp.__file__` 确认为归档内 `src\ccp\__init__.py` |
| 命令 | `.venv\Scripts\python.exe -m pytest -q` |
| 结果 | **238 collected / 238 passed / 0 failed / 0 error / 0 skipped**；exit 0；53.69s |

## 证据

- `pytest-collect.txt`：末行 `238 tests collected in 1.32s`，exit 0。
- `pytest.txt`：末行 `238 passed in 53.69s`，exit 0。
- `pytest-summary.json`：提交、归档 SHA256、解释器、`ccp_file`、计数、耗时。

## 口径

- 这是 **bb269ba 的完整源码归档**，不是当前工作树；`PYTHONPATH` 指向归档 `src`，排除了 staging 可编辑安装的干扰。
- 238 通过对应 `bb269ba`；不改写 227/233 历史基线，也不把 238 当 RC 252 目标达成（仍差 14 条，D04）。
- 未访问 8787/生产库；pytest 只用临时目录。

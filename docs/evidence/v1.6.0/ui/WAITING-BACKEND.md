# 等待后端提交：align persona disclosure and config contract

当前 `r1-on-v151` HEAD 为 `08c04e2`，`git log --all` 中没有目标 commit。阿拓的后续后端改动仍在本工作区未提交（`config_layers.py`、`services/v160.py`、`services/autoreply.py`、`tests/test_v160_*`），我没有改、也没有提交这些文件。

页面代码已完成并可在 8796 对真实 A-01 工作：

- 默认真实 API；只有 `?demo=1` 使用演示数据并显示“演示数据”。
- 启动先 `/api/fleet/bots`，选第一台真实 bot，再拉 config/persona；空列表显示“无机器人”。
- A-01 已用真实 8796 验证：3 groups 正常加载，重复 POST 返回 409 `group_bot_exists`，行数保持 3。
- A-02/A-03 等待后端五键 config、`hourly/daily`、self_disclosure 三档和 history 对齐后再跑。

**未交付**：最终 U-01–U-08 真实截图与全绿 verify；本目录旧 `U-*.png` 是 d2f17f7 的 demo 视觉稿，不作验收。

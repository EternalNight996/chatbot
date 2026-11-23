# AC-15 调度页骨架 · 验收备注

## 结论
P0 页面骨架通过本轮自检：12 组字段齐全，审批在 hash 未填/填错时 disabled，1280×720 无横向溢出，无外链/CDN，加载/空/错误/离线四态可复现。

## 环境
- Windows，Chrome 158（MengBot 内置浏览器），DPR=1，视口 1280×720。
- 页面：`src\ccp\channel\web\dispatch.html` / `dispatch.js` / `dispatch.css`。
- 体检服务：`tmp\dispatch-verify\server.py`，127.0.0.1:8895；仅本地验证，不入交付。
- 真实挂载预演：阿拓的 `python -m ccp.channel.mcp_server --port 8795 --db data\channel.db --env config\channel.env`，README 与 API 均来自 staging，未改其 py。

## 说明 / 限制
1. **8790 已由阿拓启动并验证**：16:02 起 8790 提供 `/dispatch` 与 `/api/channel/tasks`（healthz tools=28，API 5 条），正式 URL `http://127.0.0.1:8790/dispatch#/dispatch` 截图见 `11-real-8790-dispatch-1280x720.png`，全页 12 组字段见 `12-real-8790-fullpage.png`。另用同代码 8795 做过一次 8 条任务的预演，作为补充证据。
2. **控制台**：页面无 JS 异常；演示态唯一失败请求是本地体检服务未挂 `/api/channel/tasks` 的 404（页面已按需求切演示数据）。live/真实挂载态均为 0 失败请求。浏览器后台有一条 `www.google.com:443` 被环境拦截，属于浏览器自身噪声，不在页面资源列表中。
3. **审批为只读演练**：点击“批准”只弹提示，不发起 POST；已验证 state 保持 `waiting_approval`，无 approve 请求。
4. 真实数据里后端审批字段是 `decision: "approve"`，页面已做 `decision → status` 兼容；已批准且因配额排队的任务显示“已批准”，不再出现校验框。
5. 首轮无头 Chrome 直连被本机沙箱的 crashpad 拦截（`OpenProcess 0x5`），失败记录保留在 `run-20261123-154900/`；最终改用 MengBot 内置浏览器完成截图与测量。

## 未完成
- 真实审批写入（按 P0 范围明确不做；页面只做 hash 本地校验，不 POST）。
- P1 主控制台 8788 整合、移动端适配（不在本轮范围）。

# W2-08 接管演练证据

## 场景

- 8788 隔离实例：`CCP_PROVIDER=embedded`，`CCP_GATEWAY_READY_URL=http://127.0.0.1:13006/get_login_info`
- 13006 为假就绪端点（返回 `{"status":"ok","retcode":0}`），模拟已存在的外部 SnowLuma；避免触碰 3000 生产驱动。
- 不启动第二个 node：`GatewaySupervisor.start()` 先 HTTP 探测成功，只接管。

## 结果

`gateway-takeover.json`：

- 第一次启动：`running=true`、`ready=true`、`adopted=true`、`pid=null`
- 杀掉 8788 后重启：`running=true`、`ready=true`、`adopted=true`、`pid=null`
- node 进程数：before=41，after=39（没有新增；下降来自本机其它进程退出）

`ccp-restart-1.err.log` / `ccp-restart-2.err.log` 均有：

```text
httpx: HTTP Request: POST http://127.0.0.1:13006/get_login_info "HTTP/1.0 200 OK"
ccp.gateway: gateway: adopted existing external gateway at http://127.0.0.1:13006/get_login_info
```

没有 `gateway: starting node ...` 日志；`node-process-match.txt` 为 `node_matches_for_test_cwd=0`。

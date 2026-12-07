# 微信生产版隔离部署

## 目标

QQ 机器人继续使用现有总控台，不被微信开发影响。

    QQ 生产版      http://127.0.0.1:18787
    微信生产版    http://127.0.0.1:18788

## 目录隔离

| 项目 | QQ 生产版 | 微信生产版 |
|---|---|---|
| 程序 | C:\Program Files\Chatbot\ccp | C:\Program Files\Chatbot\ccp-wechat |
| 数据 | %LOCALAPPDATA%\com.eternal.chatbot\control-plane | %LOCALAPPDATA%\com.eternal.chatbot-wechat\control-plane |
| 端口 | 18787 | 18788 |
| 微信实例 | control-plane\wechat-instances | control-plane-wechat\wechat-instances |

两个目录、两个数据库、两个端口，互不读写。

## 启动

桌面快捷方式：Chatbot 微信生产版

或运行：

    C:\Program Files\Chatbot\ccp-wechat\start-wechat-production.cmd

启动后打开 http://127.0.0.1:18788

## 当前实例

    机器人：散修
    协议：wechatauto
    实例：wechat-a
    端口：19501
    账号：wxid_0zdszdtb65hc12

## 更新微信版

只替换 C:\Program Files\Chatbot\ccp-wechat，不要动 C:\Program Files\Chatbot\ccp。
QQ 总控台进程不需要重启。

## 回滚

停止 18788 进程即可，QQ 的 18787 不受影响。

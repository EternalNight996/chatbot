# 隐私清理 · 执行记录与手册（EternalNight996/chatbot）

- 执行时间：2026-11-25 03:35–03:40（中国时间）
- 方式：SSH（`git@github.com:EternalNight996/chatbot.git`），作者邮箱统一为 `mengbot996@163.com`
- 结果：**main 与 v1.0.2 已重写并强推成功**

## 一、SHA 对照

| 位置 | 旧 | 新 |
|---|---|---|
| main HEAD | `923ab84` | `721dd1b` |
| 第二个提交 | `9a4e4e7` | `dbfd386` |
| 根提交 / tag v1.0.2 | `e6fc5c7` | `80b2bdf` |

## 二、核验结果

| 项 | 结果 |
|---|---|
| 3 个提交作者/提交者邮箱 | 全部 `mengbot996@163.com` |
| 历史全文搜索 `984074316` / `2472674814` | 0 命中（`git rev-list --all` 全量） |
| `docs/qq-qr.png` | 历史中已无；线上 contents API 返回 **404** |
| HEAD 文件数 | 129（原 130，减二维码） |
| tag v1.0.2 | 指向新根提交 `80b2bdf` |
| Release v1.0.2 | 仍在，3 个附件（exe 63.5MB / msi 89.3MB / SHA256SUMS）均未丢 |
| 本地备份 | `D:\Chatbot\.qa-tmp\gh-clean\chatbot-backup-20261125.bundle`（2.5MB，重写前全量） |

## 三、残留风险（重要）

**旧提交仍能按 SHA 直接访问。** 实测 `GET /repos/.../commits/923ab844...` 仍返回 200，里面是旧邮箱和旧树；旧树里的号码与二维码 blob 同样可被按 SHA 取到。

这意味着：仓库页面和 clone 已经干净，但知道旧 SHA 的人仍能读到旧内容，GitHub 的搜索/缓存也可能滞后。

两条彻底清除路径：

1. **GitHub Support 清理（保留仓库，推荐）**：工单里给出 3 个旧 SHA，要求清除缓存对象。模板见下。
2. **删库重建（最彻底）**：用 `chatbot-clean-tree.zip` 重推，旧 SHA 立即不可访问；代价是重建 Release、重传 150MB 安装包。

### Support 工单模板

```text
Subject: Request to purge force-pushed commits containing personal data

Repository: EternalNight996/chatbot

These commits were removed from all refs on 2026-11-25 by a force-push,
but remain accessible via the REST API and still contain a personal
QQ number, a personal email address and a QR image:

  e6fc5c70ac8fcf3bf01315c1dc9357329476e66b
  9a4e4e796bb429151cc578c35f56d677f9833eac
  923ab844ae29131c8ef8f41d69e56ebf6c550d99

Please purge these objects from the repository cache so they can no
longer be retrieved. I am the repository owner.
```

入口：https://support.github.com/contact

## 四、GitHub 账号侧还要做两件事

1. **把 `mengbot996@163.com` 加进账号邮箱并验证**：否则新提交在 GitHub 上不关联你的头像（commit API 里 `author` 为 `null`）。
2. **不要勾** “Block command line pushes that expose my email”，否则用这个邮箱推送会被拒；如果以后想隐藏邮箱，应改用 `71929416+EternalNight996@users.noreply.github.com` 再重写一次。

## 五、复核命令

```powershell
git clone git@github.com:EternalNight996/chatbot.git verify-chatbot
cd verify-chatbot
git log --format="%h %ae %s" --all
git log -S"984074316" --oneline --all
git log -S"2472674814" --oneline --all
git log --all --oneline -- docs/qq-qr.png
git ls-remote origin
```

预期：只出现 `mengbot996@163.com`；三条历史搜索均无输出；`refs/heads/main` 为 `721dd1b`，`refs/tags/v1.0.2` 为 `80b2bdf`。

## 六、回滚

```powershell
cd D:\Chatbot\.qa-tmp\gh-clean
git clone chatbot-backup-20261125.bundle restore
cd restore
git push --force git@github.com:EternalNight996/chatbot.git "refs/remotes/origin/*:refs/heads/*"
```

（bundle 里保留了重写前的全部 refs。）

## 七、已知限制

- 本次未跑 pytest：沙箱禁止 pytest 创建临时目录（WinError 5），属环境限制；改动仅为字符串替换与删图，已用 `compileall` + 模块导入验证。
- 搜索引擎与第三方镜像上的旧副本无法召回；`eternalnightyeah2@yeah.net` 与两个 QQ 号在博客、crates.io 上早已公开，按“已公开”处理。
- GitHub 的 GC 不会自动删除刚被强推掉的提交；不提交 Support 工单就会一直可读。

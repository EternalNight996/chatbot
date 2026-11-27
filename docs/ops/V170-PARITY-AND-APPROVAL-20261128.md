# v1.7.0 审批与源码一致性审计（2026-11-28）

- 范围：GitHub `v1.7.0` 正式 Release、本地 `release/v1.7.0`、构建 SHA、当前 `fix/v170-channel-test`
- 方法：GitHub Git Tree API + 本地 `git ls-tree` 逐 blob SHA 对比；文档全量检索
- 结论：**代码/测试与发布包一致（PASS）；业主明文批准留档缺失（需补）；tag 与分支/证据存在文档级错位（需说明，不改历史 tag）**

## 一、审批留档审计

### 1.1 现有材料

| 材料 | 内容 | 是否业主批准 |
|---|---|---|
| `docs/evidence/v1.7.0/acceptance/ACCEPTANCE-v1.7.0-r3.md` | 验收人：阿策（开发主管兼任）；结论 PASS | ❌ 独立验收，不是业主签字 |
| `machine-artifacts-check.json` / `machine-tag-check.json` | 42 项机器核对、tag 校验 | ❌ 机器证据 |
| `PACKAGE-GATES-v1.7.0.json` / `PACKAGE-HASHES-v1.7.0.json` | 体积门禁、三包 SHA | ❌ 构建证据 |
| GitHub Release `v1.7.0` | `isDraft=false`、`isPrerelease=false`、发布于 2026-11-27 21:34（+08）；发布账号 `EternalNight996`（业主仓库账号） | ⚠️ 账号是业主账号，但 Release 正文无批准编号/签字 |
| `docs/oss/README.md:131` | 「发版必须过闸门：pytest + smoke + QA 报告 + CEO 终验，四项缺一不发」 | 规则本身要求 CEO 终验 |
| `docs/24-维护与发版规范.md` | 生产替换需小梦批准；发版负责人不替老板批准真群发/付费/删数据 | 规则本身要求批准 |

### 1.2 检索结论

- 在 `staging/docs` 全量检索 `批准/放行/签字/CEO/业主`、`v1.7.0` 证据目录、GitHub Release 正文，**未找到 v1.7.0 的业主明文批准记录**（无签字页、无批准消息编号、无审批单）。
- 已有的是「阿策独立验收 PASS」+「机器/构建证据」；这能证明**技术验收**，不能替代**业主发布批准**。
- 风险：GitHub 已按**正式版**（非预发布）公开；若业主未明文批准，与发版硬约束冲突。
- 口径：不猜测“老板口头同意”；按“未检索到留档”记录，待业主补一句/补一页。

### 1.3 补档动作（建议）

1. 新增 `docs/evidence/v1.7.0/OWNER-APPROVAL-20261127.md`：写明批准人、时间、范围（v1.7.0 正式版 / 三包 SHA）、批准原话或聊天截图引用。
2. 若业主确认此前只是口头/默许：在文件中如实写“口头批准，无签字页”，并注明补录时间；不要伪装成事前签字。
3. 在 GitHub Release 正文补一行 `Release approval: <记录路径/编号>`（不改资产，不改 tag）。

## 二、源码一致性审计

### 2.1 commit / tree 映射

| 对象 | commit | tree SHA | 说明 |
|---|---|---|---|
| GitHub tag `v1.7.0` | `25e9ca5` | `1c2fea73…` | OSS 发布树；commit 时间 2026-11-27 22:20 |
| 本地 `release/v1.7.0` | `469c38e` | `d55c7655…` | tag 之后 +2 个 docs 提交（r3 验收 + 测试数据） |
| 本地 annotated tag `v1.7.0` | `4767129` | `97bd6373…` | 构建时 tip；**不含** r3 文档（docs 在分支 tip） |
| 构建 SHA | `6273d90` | `63baf541…` | 三包实际构建提交；`6273d90..release` 的 src/desktop diff 为空 |
| 当前修复分支 | `956147e` | `2764809f…` | 含本轮 3 个飞书修复；GitHub 上不存在 |

### 2.2 GitHub 树 vs 本地 release 树（逐 blob）

- 共同文件 **2801** 个；SHA 不同 **2** 个：`README.md`、`docs/24-维护与发版规范.md`（公开版/内部版口径差异）。
- 仅 GitHub 有 **3** 个：`LICENSE`、两个**路径编码重复**的 docs 文件（`11-AI鍥炲…`、`README-楠岃瘉…`，对应本地中文名文件的乱码副本）。
- 仅本地 release 有 **25** 个：`desktop/src-tauri/resources/driver/.keep`、v1.3.0 的 10 个迁移/发布日志、v1.7.0 acceptance 的 5 个文件、1 个成本管控证据、2 个中文名 docs（与 GitHub 乱码副本同源）。
- **`src/` 与 `tests/`：0 个文件不同、0 个缺失/多余。**
- 复现命令：
  ```powershell
  gh api 'repos/EternalNight996/chatbot/git/trees/25e9ca5?recursive=1' > gh-tree.json
  git -C D:\Chatbot\staging -c core.quotepath=false ls-tree -r 469c38e > local-tree.txt
  # 逐 path 比 blob sha；src/tests 差异应为 0
  ```

### 2.3 结论

1. **代码/测试一致成立**：GitHub `v1.7.0` 与本地 `release/v1.7.0` 的 `src/`、`tests/` 逐 blob 相同；差异只在 README、运维规范、LICENSE、证据/日志。
2. **tag 分叉是文档级**：`25e9ca5` ≠ `4767129` 是 commit/提交历史不同，不是代码不同；不要把“tag SHA 不同”误报成“源码不一致”。
3. **tag 与证据错位**：本地 tag 打在 `4767129`，r3 验收与测试数据在 `469c38e`（分支 tip）。发布 tag 不含最终验收文档；v1.7.1 必须把 tag 打在**最终证据提交之后**。
4. **包与源码一致**：三包 SHA 与 `PACKAGE-HASHES-v1.7.0.json`、GitHub Release 资产一致；构建 SHA `6273d90` 是 release 祖先，src/desktop 无后续改动。
5. **GitHub 源码不含本轮修复**：`router.py` 不存在；`strategies.py` 无 `feishu:chat:`；`feishu.py` 仍是旧 `async _on_sdk_message`；`app.py` 仍是 `adapter_getter=lambda: onebot`。这与已发布包（修复前构建）一致，但**不能作为 v1.7.1 的源码**。

## 三、v1.7.1 决策建议

**建议：发 v1.7.1（patch 级），不要并入下个大版本。**

理由：
- 已发布 v1.7.0 存在真实缺陷：飞书群 @ 有入站、无出站（三个叠加缺陷）；这是“渠道全接入”主承诺，不是边角 bug。
- 修复范围小且已闭环：3 个代码缺陷 + 2 个回归测试文件，全量 658 passed / 18 skipped；真实租户群 @ 已三次收发成功。
- 补丁级最符合语义：不改 schema、不改 API 契约、不加新渠道，只修发送链路。

执行前提与顺序（**正式版仍需业主明文批准**）：
1. 业主在 `OWNER-APPROVAL-v1.7.1.md` 明文批准 patch 发布。
2. `fix/v170-channel-test` → `release/v1.7.1`；版本号统一 1.7.1；**tag 打在最终验收证据提交之后**。
3. 重打 NSIS/MSI/便携三包；F: `F:\Desktop\验证\Chatbot-v1.7.1` 隔离安装/12 接口/卸载；记录 SHA。
4. 全量回归 + 飞书群 @ 复测；证据入 `docs/evidence/v1.7.1/`。
5. GitHub：先推源码（含 `router.py` 与新测试），再发 Release；资产 SHA 与本地一致。
6. 不移动 `v1.7.0` tag；在 v1.7.1 说明中写清 v1.7.0 → v1.7.1 修复项。

若业主不批准 patch：**不得发稳定版**；可只出 beta/rc 或不发布，修复保留在分支，等下一版一起走审批。

## 四、补档清单（可勾选）

- [ ] v1.7.0 业主批准记录（或如实记录“口头批准，补录”）
- [ ] 本审计文档随 v1.7.1 发版说明引用
- [ ] v1.7.0 tag 说明：`25e9ca5` / `4767129` / `469c38e` 三者关系与代码一致性
- [ ] README、`docs/24-维护与发版规范.md` 公开/内部差异确认
- [ ] `LICENSE` 是否补进本地 release 树
- [ ] v1.7.0 acceptance 证据是否脱敏公开
- [ ] 飞书私聊 p2p 真实入站补测

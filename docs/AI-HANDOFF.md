# 当前交接（Codex / Claude 共用）

## 2026-12-15 Claude：Agent 按事实类型引用证据 AG04 + 评审留出集 JD04（模型已实测；已提交 c979e2f，未推送）

- `list_scenarios` 给每个场景带 `support`（发现 → 证据编号），`agent.grounding()` 要求每条计划引用场景所依赖发现的证据。实测（4B，评审 v14）：12 次 Agent 全部 ok、0 次退回，漏引关系帖子的问题消失。评审留出集（24 条，没参与调参，标签待用户复核）accuracy 0.875、kappa 0.75；调参集仍是 0.958。Agent 有据率 13/24 **不作结论**：同一条陈述换个编号判法会变（3 轮输出相同，1/8 条不同陈述判法不一致），现在 `agent_faithfulness()` 遇到这种情况不给分数，ROI 也不标为可引用。用户决定保留 v14 的“看望 = 住在那里”。c979e2f 连同它依赖的 Agent、网关、知识库、评审、ROI 及测试一起提交（32 个文件，干净导出后 43 项测试通过）；其余约 150 个改动文件仍未提交。分支领先远端 19 个提交，需在 Windows 上 `git push origin refactor/module-layout`（Cowork 里不能推送）。下一步：发给评审的编号改成固定值后重测三项；Agent 的 why 只写证据里的事实；用户复核留出集标签。[记录](change-records/2026-12-15-agent-citation-holdout/记录.md)

## 2026-12-01 Claude：工作台减法精修（未提交、未部署）

- 按 `$distinctive-ai-design` 只做删减和层级：删页头状态块、页脚、重复的云端/本地标签与交接说明、采集结果里与账号分析重复的“本地 LLM 分析未完成”警告、空预览图标与内框、检测占位结论和 6 张占位方法卡、结论框底色竖条、投票计数边框、运行状态流光文字；h1 降到 30px，检测结论升为结果栏最强元素；窄屏导航一行四个文字标签。业务调用、同意说明、不可用原因、进度和错误不变；服务未连接时按钮下显示“本地服务未连接”。`tsc` 通过；`vinext build` 未跑（虚拟机缺原生绑定，Windows 上构建会改写 `web/dist`）。模拟数据下 headless Chrome 走通采集→生成→带入检测→报告，320–1440 无溢出；Windows Edge 实看检测页。3100 开发服务与采集服务由 `logs/run/view-studio.cmd` 启动后仍在运行。[规格](specs/studio-subtraction-polish.md) · [记录](change-records/2026-12-01-studio-subtraction-polish/记录.md)

## 2026-11-29 Claude：计划书 v3（未提交）

- `docs/proposal/2026-11-proposal/main.tex` 补入评审收敛（18 次修改、最终 accuracy 0.958、κ 0.917、两次运行一致、关闭服务端前缀缓存）、Agent 3/7 有据（开发数字）、演示站 11 页幻灯片。输出同目录 `TraceBeforeTrust_Proposal_Yang_v3.pdf`（15 页）；改前源 `main-v2.tex`。[记录](change-records/2026-11-29-proposal-update/记录.md)

## 2026-11-28 Claude：演示站 Hallmark polish + 首页改用作者本人照片（已上线，未提交）

- 按 `$hallmark` polish 深度去掉生成感痕迹（小标签、大写字距、中点串、箭头、状态点、光圈、毛玻璃、纯黑白等），版式与文字不变；sloplint 22 FAIL/43 REFLEX → 0/0，链接与脚本钩子全保留。欢迎页标题与“开始”从第一帧可见，开场结束后光点停在作者单人脸部（`owner-face.jpg`，`hub_public.py` 白名单已加并重启）；和朋友的合照只在第 6 页作为输入照片。渲染层未跑（无 puppeteer-core）。[记录](change-records/2026-11-28-demo-hallmark-polish/记录.md)

## 2026-11-28 Claude：演示站重构为幻灯片式演示（已上线，未提交）

- `collector/demo/index.html` 整体重写为 11 页全屏幻灯片：欢迎（粒子开场自动播放）→ 猜真假 → 公开足迹 → 风险卡片 → 伪造文件 → 声音 → 视频 → 检测 → 清单 → 现场运行 → 技术细节。同一粒子场作全站背景；每页一个交互点、左下角小技术标注。取代同日的“开场 + 原页面”。本地两案例桌面/手机截图、线上实看通过；离线快照待 `update-site.ps1 -CodeOnly`。[规格](specs/demo-intro-signal-trace.md) · [记录](change-records/2026-11-28-demo-deck/记录.md)

## 2026-11-28 Claude：演示站开场“信号追踪·粒子重组”（已上线，未提交）

- `collector/demo/index.html` 顶部加滚动驱动的 canvas 开场：帖子碎成光点 → 聚成输入照片 → 镜头穿行 → 重组成生成视频画面 + 克隆声音环 → 雷达扫描并标出该案例真实的检测结论（主案例“需人工复核”，/ray“AI 生成”）。减少动态效果时不显示，可跳过。本地两案例、桌面/手机截图验收，线上已实看；离线快照待下次 `update-site.ps1 -CodeOnly`。[规格](specs/demo-intro-signal-trace.md) · [记录](change-records/2026-11-28-demo-intro-signal-trace/记录.md)

## 2026-11-28 Claude：计划书补入近期改动（未提交）

- 桌面原 PDF 没有源文件，按用户选择从 PDF 重建 LaTeX：`docs/proposal/2026-11-proposal/main.tex`（图 1–4 从原 PDF 裁出）。新增 2.6 检索与评审背景、3.7 工程层与表 4 实测结果（含 11-28 评审稳定性新数字）、CF5/CF6 第一版状态、评估与局限补充、6 篇参考文献。输出桌面 `TraceBeforeTrust_Proposal_Yang_v2.pdf`（15 页），原 PDF 未动；中文版未更新（找不到源）。[记录](change-records/2026-11-28-proposal-update/记录.md)

## 2026-11-28 Claude：评审稳定性检查 JD03 + 评审提示词 v14（未提交，模型已实测）

- `eval/judge.py`：每条陈述单独一次调用；`stability()` 把同一批陈述不走缓存、打乱顺序判 3 次，全部一致且只有一个模型才报告有据率；`LOCAL` 加 `cache_prompt: False`（不加时同一提示词两次运行会差一条）。评审提示词按用户规则调到收敛（共改 18 次、6 次有进步、连续 5 次无进步后停在 v14）：4B 在 24 条校准集上 accuracy 0.958、kappa 0.917、recall_supported 1.0、recall_unsupported 0.917，连续两次运行相同（调参集成绩，不是独立验证）。Agent 有据率 0.429（7 条），4 条不支持都是 4ded5b40 的理由提到伴侣关系却没引用写明关系的帖子。待用户定：v14 的“去看望 = 住在那里”是否保留（否则退回 v9）。下一步：Agent 按事实类型校验引用后重测；重新生成 `docs/ROI.md`；另写一批没参与调参的校准样本；`eval-all.ps1` 没改。[记录](change-records/2026-11-28-judge-stability/记录.md)

## 2026-11-27 Claude：品牌统一 Trace Before Trust + 运行透明（已上线，未提交）

- 工作台/旧首页/README 改名 Trace Before Trust，3101 重建为深色风格。2026-11-28 改版：lab 标题下一行“当前步骤”状态（聊天助手式，点开看步骤与 token/缓存/路由），demo 改为“How it works”五步 + 工程卡片，不显示调用追踪；采集历史已去掉。`update-site.ps1 -CodeOnly` 可只重启重建、不跑付费展示。演示页音色克隆实测失败于 Chatterbox（疑似 8015 的 4B 占显存，未验证）。[记录](change-records/2026-11-27-brand-run-transparency/记录.md)

## 2026-11-27 Claude：数据库、LLM 网关、工具调用 Agent + MCP、LLM 评审 + 回归门禁（未提交）

- 新增 `store.py`（SQLite `logs/app.db`）、`llm_gateway.py`（个人数据只发本机、重试/降级/缓存/Schema/追踪成本）、`agent_tools.py` + `agent.py`（工具调用 Agent，引用校验 + 修复 + 规则兜底）、`mcp_server.py`（默认不开放原文）、`eval/judge.py` + `gate.py` + `baseline.json`；一键 `scripts\eval-all.cmd`；CI 加关键词检索门禁。实测（4B，经独立审查重算）：评审 kappa 0.667（24 条合成样本）；Agent 12 次 9 ok、3 次兜底（d90f6fbc 英文输出截断）；有据率因裁判在真实数据上不稳定，不作结论；门禁 7/7；367 项测试仅 `test_server.py` 3 项旧失败。待办：重启 8003 让线上走网关；Azure 需用户密钥；MCP 未接 Claude Desktop 实测；最终答案 Schema 交给模型做语法约束。[记录](change-records/2026-11-27-ai-engineering-platform/记录.md)

## 2026-11-27 Claude：骗局知识库 RAG + Azure 接入 + ROI（未提交）

- `collector/scam_kb.py` 给每个骗局场景引用公开真实案例（42 条，类型过滤 + BM25 + e5 混合）；Azure OpenAI / AI Search 可切换（只发场景类别，不发个人资料）。`scripts/scam-kb.cmd` 一键入库、评测、生成 [ROI](ROI.md)。程序测试 329 项仅 3 项旧失败。待办：重启 8003 让工作台显示案例；用户提供 Azure 密钥后实跑 KB06；demo 页还没展示案例。[记录](change-records/2026-11-27-scam-knowledge-rag/记录.md)

## 2026-11-27 Claude：公开演示页与工作台统一风格（已上线，未提交）

- `collector/demo/index.html` 换成工作台的 Hallmark Midnight 令牌与布局，文案和接口不变。sloplint 0 FAIL/0 REFLEX/0 WARN，线上实看中英文、/ray、375px 通过。网关从磁盘读页面，保存即上线；离线快照待下次 `update-site.ps1`。[记录](change-records/2026-11-27-demo-visual-unify/记录.md)

## 2026-11-26 Codex：工作台视觉重设计（未提交）

- 用户要求同时使用 gestalt-ui 与 Hallmark。采用 Console 纸面配色，深墨导航、铜橙主操作、深色媒体监看区，采集与检测改成按证据分栏的界面。Hallmark 浏览器检查 0 FAIL、0 REFLEX、0 WARN。现有 3100 上四种屏宽双语和模拟操作通过，构建、类型检查和两项渲染测试通过。未执行真实业务请求、生产部署、提交或推送。[规格](specs/studio-gestalt-layout.md) · [记录](change-records/2026-11-26-studio-visual-direction/记录.md)

## 2026-11-21 Claude：公开展示站第二个案例 /ray（未提交）

- 用户要两个展示页：原案例不变，加 Ray老师（已同意公开展示）。`showcase_pipeline.py --case ray`、网关 `/ray` 与 `/showcase/ray/...`、页面按路径切换文案并隐藏现场运行、离线副本包含 /ray。Ray 的照片只计数不转载，唯一用到的照片先裁成只有他本人；台词不含任何亲属名字。
- 2026-11-26：计划书式 (7) 已实现为 `collector/scenario_scoring.py`，接入 `account_risk`（`scenarios`/`previous_ranking`）、`warning_card`（按排名出示意稿并写因子值）和工作台分析区。待办：Prompt Lab 的 Qwen(8015) 开着时复验改写；修 `test_server.py` 3 项旧失败后跑 web build；“人脸/声音样本”是否计 S=3 待用户定；demo 页未接场景排名。Ray 声音按句生成两版待用户选（`voice-pace/`），选定后再付费生成视频。[记录](change-records/2026-11-26-scenario-scoring/记录.md)
- 2026-11-21：改用好友可见的当前采集 d90f6fbc；修了“曾经就读：”分类 bug 与生活纪事日期被当成出生日期的误报；已生成 `showcase/ray/20261121T014914Z`（年长 Ray、室内、母亲/银行冻结场景），分析是规则版（本地 Qwen 输出被联系方式守卫拒绝）。只改分析可双击 `refresh-ray-analysis.cmd`（不付费）。待用户确认后双击 `publish-site.cmd`。
- 下一步：用户双击 `logs/talking-head-hub/run-ray-showcase.cmd` 生成（不上线）→ 检查人像裁剪、参考音频是否是 Ray 本人声音、视频里没有第二个人 → 双击 `publish-site.cmd` 发布。[记录](change-records/2026-11-21-ray-showcase/记录.md)
- 未解决：`run-optimize-4b.cmd`（语义自动调优）在修复 WSL 启动后尚未重跑。

## 2026-11-19 Claude：骗局示意稿 + 语义相似度评分（未提交）

- **骗局示意稿**：`collector/warning_card.py` 单一入口，接口 `POST /crawl/jobs/{id}/warning-card`，风险报告旁按钮；2026-11-20 改为统一输出一个 `warning-cards.pdf`（先英文页、后中文页）。用户决定加 Qwen 措辞改写：只发规则批注到本机 8015，提示词 `prompts.json` 的 `warning_card_rewrite`，逐条守卫失败退回原文。12 项程序测试、前端类型检查、Claude 工作区真实打印通过；**未做**：Windows 上点按钮出图（W07）、Qwen 改写实跑（W09）、`npm run build`；公网 Hub 不放行该接口（用户 2026-11-20 决定）。[记录](change-records/2026-11-19-warning-card-agent/记录.md)
- **语义相似度**：`collector/eval/semantic_server.py`（e5-small，CPU，8018），独立环境 `collector\.semantic-venv` 已安装（`scripts\setup-semantic.cmd`），`start-prompt-lab.ps1` 顺带启动。审核草稿改为 `method='semantic'`，字面分数只记录。2026-11-20 按用户授权用本地测试选值：threshold 0.953、min_delta 0.025（网页、审核草稿、优化器默认三处）；固定输入指向新草稿 `081f1432…`，套件指纹 `db4aa738…`，material 指纹不变；基线（重新计分）2B 0.890、4B 0.929 均未达阈值。下一步：真实 Qwen 自动调优运行。[记录](change-records/2026-11-19-semantic-similarity/记录.md)正在运行的 8016 需重启才会加载新代码。
- 不提交、不推送、不部署；Claude 独立审查未进行。

## 2026-11-11 Claude：产品缺口 2/3/4 + 两份方案（未提交）

- 账号分析逐段改写与输出守卫、冲突证据对 T1–T3、Prompt Lab 语义底线检查：代码与程序测试完成，**未做 GPU 实跑**。T4 冻结用例与命令见 [记录](change-records/2026-11-11-product-gaps/记录.md)。
- Prompt Lab 已有 6 条真实输出经 Claude 独立复核：格式全通过、语义全不通过（只复述琐碎事实，漏母亲邮箱等重点暴露）。
- 新方案待用户决定：[合成人像图片检测](specs/synthetic-portrait-image-detection.md)、[常驻实时展示站](specs/live-showcase.md)（用户不要静态站；`deploy/cloudflare-showcase` 只作离线兜底）。
- `git status` 报错来源：`talking-head-lab-pages`、`talking-head-lab-product-gaps` 两个 worktree 目录已不存在（prunable），在 Windows 上运行 `git worktree prune` 即可；本次未执行（会删除 .git 内文件）。

## 公网仅Talking-head Hub（2026-10-18，已部署并验证）

用户确认收到PIN后决定仅Hub对外。旧Prompt Lab隧道已关闭、公共Origin撤销；8016本机health200、公共Host被拒绝。新邮箱PIN隧道仅至8017网关，根进入/studio，3101生产构建及固定8002/8003业务API；runs/drafts/Prompt Lab/Vite调试/OpenAPI均404。原3邮箱白名单保留，配置/URL仅ignored logs/talking-head-hub/public-access.json。新公网未登录GET302/POST401；网关模拟精确公网Host：页面与业务health200，无Origin写403、合法Origin空输入422（无任务）。真实Edge本机页面标题/品牌Talking-head Hub、采集连接、各面板和静态资源通过；未代用户完成新网址OTP。6项Hub＋105项Prompt Lab＋22项临时Git＋2项HTML测试、构建/ruff/PS语法/diff通过。AGENTS/指南/入口/测试/品牌文件纳入一键Git审核；旧启动入口仅转Hub，不恢复Prompt公网。保留失败及修复见记录2026-10-18-talking-head-public-access，验收证据verification.json。无新模型生成、未提交/推送、Claude未调用。下一步用户用新网址及原邮箱登录；重启隧道URL会变化。

## Prompt Lab 输入压缩（2026-10-15完成，当前行为）

用户确认紧凑JSON/去Facebook跟踪参数/共享R来源表。请求副本已实现，94项Prompt Lab测试及ruff通过，原文/时间/空字段/28文字5原图与固定指纹不变；旧数字编号也兼容。普通非证据输入不压缩，不改生产8002。真实Qwen3.5-2B两次＋正式8016接口一次均正常stop/格式通过/分类personal；实际输入8707→4957 tokens，进一步省43.07%，不是估算；内容语义未验收。原服务未启动，隔离8015采用同模型参数保留WSL会话启动，8016已加载；生产健康探测超时，未修改或重启生产。页面JSON折叠、完整UUID复制、紧凑模型输入和原件来源追溯、移动布局均通过，页面0额外生成。未提交/推送。规格prompt-input-compaction.md，记录2026-10-15-prompt-input-compaction。下方“压缩未实施”为旧状态，已由此条取代。

## Prompt Lab 模型短编号（2026-10-14完成，当前行为）

功能已按用户要求本地提交：`3b2d102446597eda4ea2bff0387a6fc98ba823a1`，未推送。87项测试及ruff提交前复验通过，其他用户改动未夹带。只读token审计完成，0新增生成：当前材料文字6687tokens（整次8707），紧凑JSON可省1419；再去Facebook跟踪参数并共享来源表合计可省3750（各方案不能相加），仅分词测量，未实施或做新生成验收。system仅267tokens，优先压缩传输元数据；5张图及原文不删。结果token-audit.json及本任务记录；交付文档独立提交。

用户确认全局UUID留存储，模型用本批E1/M1；此条替代下方早期“Prompt Lab模型用完整UUID”的状态。请求/Schema/媒体标签/编号检查已统一转换，原始短编号回答与回映UUID结果分开记录，选图也回映真实媒体；不改生产8002。87项Prompt Lab程序测试及ruff通过；固定28文字/5图、提示词、采样参数及指纹不变。真实模型2次＋正式8016接口1次均格式通过、正常停止；prompt_tokens 11933→8707（约27%，包含移除存储展示字段），内容语义未验收。8016空闲重启完成（核对Python启动器与监听子进程），8015不重启；真实页面默认正文/JSON折叠/UUID复制/移动布局通过，页面验收0额外生成。原件SHA未变；未提交/推送，Claude未调用。规格prompt-evidence-short-ids.md，记录2026-10-14-prompt-evidence-short-ids。下一步如需提升内容质量另定验收，不把格式通过当语义通过。

只写**现在的状态和下一步**，保持一页以内。过程与证据在 `docs/change-records/`，不要把流水账写在这里。

更新：2026-10-10 03:00（Pacific/Auckland），Claude（发布状态）；Prompt Lab 一节由 Codex 维护。

## 现在的状态

| 项目 | 状态 |
|---|---|
| 源码 | 唯一源码 `D:\project\facebook\talking-head-lab`。目录重组已发布：PR #1 合并到 `main`（合并提交 `1ca7a65`），CI 两个 job（Python 测试、Web 构建）在 PR 和 `main` 上均通过 |
| 未推送 | 本地分支 `refactor/module-layout` 在合并之后又有 Prompt Lab 的 2 个提交（`9474bca`、`9b8514f`）及本次交接更新，尚未推送 |
| 运行服务 | 已切换到本仓库：3100 界面、8003 采集、WSL 8002 推理均来自这里（Codex 完成 T0–T3，AC01–AC05 通过，88 项程序测试与前端构建通过） |
| 功能实测 | Claude 在运行中的网站完成 T4：爬取、导出、账号分类、私人账号分析、音色克隆、四个本地视频模型、检测与界面交接均通过；详情见 [切换记录](change-records/2026-10-09-module-layout/记录.md) |
| 修复 | `3097796`（超长语音报错显示真实原因、去掉 JoyVASA 残留的背景进度文字）已部署，报错已复验；`8293d12`（TruthScan 云端复核默认不勾选）已在界面确认 |
| 回退 | WSL 备份 `/opt/media-app/backup-before-module-layout.tgz`；旧目录 `D:\project\NZ\cv` 保持只读 |

## 下一步

1. 本地同步 `main`：`git fetch origin main:main`。
2. 推送 Prompt Lab 的提交并开第二个 PR，CI 通过后合并（需要用户决定是否发布 Prompt Lab）。
3. 之后的新工作从最新的 `main` 开分支。

## 等用户决定

- LICENSE 采用 MIT 仍是草案。
- 付费云端接口（腾讯 YT HumanActor、TruthScan）未实测，只确认了就绪状态。

## 独立提示词评测（Codex）

Prompt Lab已完成本地工具验收（2026-10-10）：Qwen3.5-2B Q8_0＋视觉文件，独立8015/8016、32K；网页＋CLI、自动客观检查/并排比较/原始报告/独立人工复核。[指南](guides/PROMPT-LAB.md)。21项程序测试和lint通过；10次真实生成，8例矩阵每提示词2/4客观通过，图片数字和视频JSON失败保留，不能说模型语义全通过。已有Edge实点/下载/复核/布局/停止重启验证通过。未替换生产提示词/未停改8002；未调用Claude独立审查。功能提交`9474bca`已完成，尚未推送；记录2026-10-09-prompt-lab，回退用git revert该号。原权重/日志/媒体不提交。

## Prompt Lab自动改写（正在实现）

2026-10-11活动默认已恢复正常反诈，唯一维护入口prompts.json的prompt_lab组（4字段）；Python/HTML/旧审核包不再覆盖默认。无效审核JSON已修复，22条文字/11原件/12批保留。52项相关程序测试/lint通过；8016已加载新代码，真实页面中央入口、桌面/移动、旧包切换和下载验收通过，0生成/POST、无活动任务。Prompt-Lab.code-workspace简化显示必要文件，其他实验隐藏不删除。依前次要求未做Ray/Qwen语义实跑；语义模型未安装。本地功能提交53e9839已完成，未推送；Claude未调用。规格prompt-lab-single-entry.md，记录2026-10-11-prompt-lab-single-entry。

## 仍未解决

- 账号分析正文质量：10 个合成用例 7 个通过人工语义检查。
- `account-warning-conflicts.md` 的 T1–T4 未实现。
- 模型安装与评测脚本改路径后只做过语法检查。
- 图片检测对合成人像的判别偏弱（本次实测 5 个模型中 4 个判为真实）。

## Prompt Lab 一键提交脚本

2026-10-11cmd双击入口、薄PS包装、单Python审核主体已完成，无新增依赖。默认范围仅Prompt Lab，本地提交；可选-Push不强推。19项临时Git集成测试及52项原程序测试通过，真实PS入口主仓库CheckOnly通过，未由脚本暂存/提交/推送主仓库。已有暂存/冲突/受检源变化/程序检查失败停止，提示词变化需已有匹配实测和人工复核。输出精简摘要和完整本地报告，记录真实提交和revert命令。本地功能提交7b0e34c已完成，未推送；入口正常模式无工具改动时返回no_changes、不创建空提交；4个旧评测改动保持未提交，Claude未调用。规格prompt-lab-auto-commit.md，记录2026-10-11-prompt-lab-auto-commit。

## 采集时间／全局证据ID（2026-10-13）

用户选择更长全局ID。唯一facebook.py已支持datetime/epoch、日期链接title/aria-label/可见文字，主帖和评论时间隔离，媒体继承同帖时间；原始标签/时间来源/UTC captured_at保留，事件日期及相对时间不冒充发布时间。新采集E_/M_完整UUID持久保存；账号规则、桥接、审核与Schema兼容并保留时间，下载asset id/URL不改。页面短标签，详情可复制完整ID；旧E数字/M数字只兼容历史，旧原件与报告不改。

原固定28文字/5原图字节顺序不变，发布新UUID/时间元数据审核包（新指纹）。旧Ray来源文件SHA不变，只有明确且唯一的已采配文日期回补，6文字/5图片带发布时间，其余缺失不猜。爬虫已做本地真实浏览器测试，未Facebook在线复采；collector8003及Prompt Lab8016已加载，8015不重启。前端构建通过。17采集/接口＋60账号＋78Prompt Lab＋10服务器共165项程序测试/ruff通过，长UUID同5图模型3/3及正式接口1/1正常结束、格式通过；内容语义和生产GPU账号模型未验收。

固定输入仍正常反诈、仅格式阶段；Schema在生成阶段限定结构与实际ID列表，不补写答案或替换原引用。页面真实核对短标签/完整UUID复制/时间/移动布局，0额外生成。MD只是人看清单，模型读审核数据与图片字节。生产账号API旧校验已改为兼容UUID及可空时间/来源字段，17采集/接口与10服务器测试通过；共用模块collector/evidence_ids.py和生产API已同步GPU并重启，实际OpenAPI确认可空时间字段/未知字段拒绝，源码SHA与工作区相同（2026-10-14）；未新增生产模型生成。其他4旧评测和用户Git脚本不夹带，未调用Claude。规格crawl-time-global-evidence.md，记录2026-10-13-crawl-time-global-evidence。下一步实际采集时核对Facebook当前页面日期。功能提交aeefb53已完成，未推送；回退代码后需同步/重载服务，固定材料指针在ignored logs需单独恢复，完整号及运行源码备份见交付记录。

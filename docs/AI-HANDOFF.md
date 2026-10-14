# 当前交接（Codex / Claude 共用）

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

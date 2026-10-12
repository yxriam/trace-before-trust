# 当前交接（Codex / Claude 共用）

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

## Prompt Lab易读输出／多图选择（2026-10-12）

用户要求最长token、默认正文与修改原因、模型挑5/6张帖子图、视频可选。已在本地8015/8016加载：max_tokens=-1及--no-context-shift（32K窗口）；thinking关闭，分析/选图/提案均最长。prompts.json/prompt_lab唯一入口新增selector；18图候选池，Qwen根据配文/来源挑5/6图后一次读取，选择冻结且计预算，关联未知不补造。默认文字＋多图用例，视频关闭可选；原始JSON、thinking和diff折叠，易读HTML报告同步。Ray较新c14仍53→28正文、18图/2可用视频、另2视频仅链接，原件未改。

71项程序测试/ruff及Edge桌面移动验证通过（JSON默认隐藏/展开可查、视频可选、0页面写请求、审核未勾选）。真实总3请求：首次5图因过严数量检查失败已保留并修复；再次选5图及一次多图分析正常结束、不截断。分析basis结构错误、分类与正文不一致，语义未通过；未做整轮优化/ASR。提案最长仅程序验收。旧审核包和原始失败不改；其他4个旧评测改动与用户Git脚本保持未提交，未调用Claude。规格prompt-lab-readable-multi-image.md，记录2026-10-12-prompt-lab-readable-multi-image。下一步由用户审核新包后运行，关注分类/段落结构；本地功能提交43a9efc已完成，未推送；回退git revert该号后重载Prompt Lab，交付记录含完整号。

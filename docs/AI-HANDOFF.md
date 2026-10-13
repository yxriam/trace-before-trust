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

## Prompt Lab固定图文／格式稳定（2026-10-13）

用户决定先固定图文、只验格式。本地fixed-input.json指向冻结审核包：同一28条文字＋M8/M18/M20/M21/M22五张真实图及顺序，不重新选图；MD是人看清单，不是模型输入，date为空不表示caption无日期。网页默认和“重新载入固定图文”始终该材料，编辑/导入/视频切换禁用；后端检查指纹、检查项和参数，拒绝静默换为模拟全文字。CLI默认同样核对，非固定实验需显式--experimental-input。

prompts.json唯一入口已保存简短格式system与格式阶段goal；结构约束JSON Schema只作用account_warning用例，限定四字段、数组对象、编号和门控。真实19次对照：旧提示词0/3、格式提示词单独0/3、同提示词加Schema3/3，再连续10/10全部格式通过且stop。主要贡献是生成阶段约束，不是提示词独立保证；没有后处理修补原输出，未验收内容语义。每条请求保存实际材料指纹/结构模式，完整字段错误给改写器。

78项相关测试/ruff通过，既有跨来源HTTP测试偶发Win10053日志保留后重跑通过。8016固定模式和页面只读检查通过：旧链接也加载固定包、反复载入不变、5图/28文字、100%格式显示、JSON折叠、移动无溢出、未勾审核；运行API篡改材料400拒绝且无模型调用；正式API另1次同指纹5图格式通过，任务累计20模型请求。8015未重启、32K/max_tokens=-1/thinking关闭。无新采集/ASR，未调用Claude，其他4旧评测及用户Git脚本不夹带。规格prompt-lab-fixed-format.md，记录2026-10-13-prompt-lab-fixed-format。下一步才评内容质量。本地功能提交c97a16b已完成，未推送；回退该提交后重载8016，固定材料指针在ignored logs需另行处理，完整号见交付记录。

# 本地提示词评测：Prompt Lab

模型：Qwen3.5-2B Q8_0；网页与CLI共用评测逻辑。所有请求发往本机，运行记录在忽略的 `logs/prompt-lab/runs/`。首版自动测试和比较用户提供的提示词，不自动改写、不修改生产账号提示词。

## 启动

在仓库根目录运行：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/start-prompt-lab.ps1
```

打开 http://127.0.0.1:8016 。模型端口8015，初始上下文32768，单请求串行。点击“载入示例”可看到两条通用提示词和两个合成文字用例。

首次安装（已有WSL Ubuntu-22.04、CUDA12.8及模型运行时Python）：

```powershell
wsl -d Ubuntu-22.04 -- bash /mnt/d/project/facebook/talking-head-lab/inference/install/install-prompt-lab.sh
```

安装在独立 `/opt/media-models/prompt-lab`，不会替换8002的模型或原llama.cpp。编译commit与模型revision/SHA留在该目录install-manifest.json。目录创建需要本机已有sudo权限；目录已有且可写时不需要sudo。安装约2.7GB模型与视觉文件，编译另需空间。用户当前机器已完成安装与校验。

提高上下文需停止这个工具后再启动（不停止其他服务）：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/stop-prompt-lab.ps1
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/start-prompt-lab.ps1 -Context 65536
```

模型标称262144上下文不等于当前12GB显存能跑满；本轮只启动32K并实测约12.6K输入。图片/视频帧同样占token，当前视频采样1fps、图片最多2048视觉tokens。视频音轨未分析，需要另加ASR。

## 网页流程

1. 编辑提示词名称和system，可添加最多10条；用例id与name各自唯一。
2. 输入或导入测试配置。为每例设置input和checks；没有checks显示“未评分”。
3. 图片或视频用media声明，与“本地图片/视频”选中的文件同名。网页把用户选择的文件转为本地data输入；不取远程URL。
4. 设固定temperature、top_p、seed、输出上限、是否思考与重复次数；开始测试。同一用例的不同提示词响应并排显示。
5. 查看原始输出、原始断言、客观检查、tokens/耗时/finish_reason。客观通过率不是语义准确率。
6. 手动选择语义通过/失败并写原因，点击“保存复核”。它写独立review.json，不改模型原始响应。
7. 下载JSON、复核记录或打开HTML报告。历史结果不会因为新一轮被覆盖；进程中断的历史只修正展示状态，不覆盖原记录或自动重发。

“停止后续测试”不会立即中断已经提交的模型请求；当前请求结束后不再发剩余请求。每轮最多100次请求，每个媒体最多24MiB，每例最多8个媒体。采样配置与输出上限均记录；输出截断不算成功。

## 命令行

```powershell
collector/.venv/Scripts/python.exe collector/eval/prompt_lab.py run --suite collector/eval/data/prompt-lab-example.json
```

返回run id与报告路径。模型离线、运行错误、断言失败均保留；有失败退出1，配置错误不发模型请求。CLI媒体path相对于suite文件所在目录；可显式选用其他本机端口：`--endpoint http://127.0.0.1:8015 --model qwen3.5-2b-prompt-lab`。

配置结构：

```json
{
  "prompts": [{"name": "a", "system": "只输出要求的JSON。"}],
  "cases": [{"id": "example", "input": "输出JSON：value=3。", "checks": [
    {"type": "json"}, {"type": "json_equals", "path": "value", "value": 3}
  ]}],
  "settings": {"temperature": 0, "top_p": 1, "max_tokens": 512, "thinking": false, "repeat": 1, "seed": 42}
}
```

媒体：`"media":[{"type":"image","path":"image.png"}]`，视频type为video。网页导入同一配置后需显式选择对应媒体。基准答案/checks不发给模型；只有system、input和媒体进入请求。报告保存原始断言及安装时的模型revision/SHA上下文，不把它们当作模型推导内容。

## 可用客观检查

| type | 参数 | 验证内容 |
|---|---|---|
| json | 无 | 整段是合法JSON；代码围栏不算合法JSON |
| contains / not_contains | values字符串数组 | 必须包含/不得出现的文本，不区分大小写 |
| regex | pattern | 正则匹配；这是用户定义的检查，不是语义判断 |
| json_equals | path、value | 点路径字段与预期JSON值相等，如items.0.count |
| allowed_ids | values、可选path | 非空编号数组仅来自允许集合，默认evidence_ids |
| quotes | sources字符串数组 | 已引用文字能在原文逐字找到，不将翻译伪装原文 |
| no_duplicate_paragraphs | 无 | 检测完全重复的较长段落；不保证识别所有近义重复 |

这些检查不能完全验证事实正确或危险场景是否合理，需要人工复核。若将评分标准设成只匹配几个词，仍可能漏掉条件/后果/动作遗漏。

## 固定多模态自测

```powershell
collector/.venv/Scripts/python.exe collector/eval/data/build-prompt-lab-smoke.py
collector/.venv/Scripts/python.exe collector/eval/prompt_lab.py run --suite collector/eval/data/prompt-lab-smoke.json
```

使用已有FFmpeg生成ALPHA/731图片与红→蓝短视频，另含字段提取和长文档，两提示词共8次。本轮首次真实输出每提示词2/4客观通过；图片数字读错，视频带代码围栏。失败输出未修成成功，不代表所有Qwen任务质量。详见 [本轮记录](../change-records/2026-10-09-prompt-lab/记录.md)。

## 停止与回退

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/stop-prompt-lab.ps1
```

只停止校验身份的Prompt Lab PID。原8002及现有网页/采集服务不在脚本目标中。代码回退用本任务实际提交的git revert；模型与历史报告留本机，需要时重新启动即可。账号分析仍遵守先分类、仅私人进入生产风险模型；本工具是独立通用评测，不自动接管账号流水线。

## 当前入口与必要文件（2026-10-11）

提示词维护入口只有 `collector/eval/prompts.json`，Prompt Lab使用 `prompt_lab` 组的 `system`、`locked_rules`、`proposer`、`goal`。上方提示词管理区与直接编辑这个JSON操作的是同一文件；默认展示只读，不再从Python、HTML或旧审核包读取另一份默认指令。修改在下一次任务生效，本轮任务使用已冻结配置并记录SHA。候选与原报告是运行快照，不是另一个维护入口。

| 文件 | 为什么运行需要它 |
|---|---|
| `prompt_lab.py` | 网页HTTP服务、模型请求、评测与报告 |
| `prompt_lab.html` | 用户页面 |
| `prompt_optimizer.py` | 有预算的自动改写循环 |
| `prompt_similarity.py` | 字面相似度；语义服务未安装时不会伪造语义分数 |
| `prompts.json` | 唯一默认提示词配置 |
| `prompts.py` | 加载及校验配置、为材料包附上当前默认 |
| `prompt_store.py` | 页面编辑、确认、并发保护与旧版本存档 |
| `data/prompt-lab-example.json` | 默认合成材料与检查，不保存提示词 |

运行还需要已有Python虚拟环境、本地Qwen/视觉权重和llama.cpp。`scripts/start-prompt-lab.ps1`、`stop-prompt-lab.ps1` 与 `inference/install/prompt-lab-runtime.sh`负责独立8015/8016启停；不调用模型生成。

`Prompt-Lab.code-workspace`是VS Code简化视图，仅隐藏其他实验文件，不删除它们。可用VS Code打开该工作区，或运行其“启动 Prompt Lab（不自动生成）”任务。

其他文件：`prepare_prompt_review.py`只在准备采集审核包时需要；`eval_*.py`与其他data文件是账号专项评测；`build-prompt-lab-smoke.py`生成合成测试媒体；`tests/test_prompt*.py`用于开发验证；`docs/`是规格/指南/记录。`.prompt-history/`、`logs/`、`crawl-data/`为本地版本、报告、审核材料及原件，不提交Git、不作为默认模板。首次安装脚本只用于安装，不需每次运行。

审核包只存材料、媒体、参考和数值参数；历史模板不会覆盖当前默认。图片/视频分批输入，原音轨供播放或人工转写，空白不等于已理解语音。资料与引用、原件及其来源保留，不补造。参考只供评分，不进入生成或候选提出请求；当前字面相似度不是语义正确率，一个账号的分批材料不能证明跨账号通用性。

页面载入/导出不运行模型。审核并勾选确认后再点击“开始自动改写”；全部候选、差异、失败与停止原因保留，最佳候选只下载，不自动写回生产或中央配置。若需采用最佳候选，通过同一个prompts.json管理区审核保存。

本轮按先前用户要求停在实际生成前：52项程序测试与页面验收不替代真实Qwen语义验收，语义向量模型尚未安装。

## 一键审核提交

双击 `scripts/auto-commit-prompt-lab.cmd`，或执行：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/auto-commit-prompt-lab.ps1
```

脚本只选定Prompt Lab运行文件、相关测试和说明，显示/保存受检diff与SHA，检查通过才暂存和本地提交；随后另作交接记录提交。现有其他账号评测改动、个人采集资料、日志、权重不混入。有已有暂存、Git冲突、检查失败或检查期间内容变化则停止，不强推、不reset；提交失败时保留暂存方便检查。默认提交说明是`chore: update Prompt Lab after automated checks`，可用`-Message "fix: 你的说明"`指定。

`-CheckOnly`只审核，不暂存/提交/推送；`-Push`明确启用提交后正常推送origin当前分支。推送失败保留本地提交，报告记录真实状态，不把失败说成没发生提交。每次本地报告在`logs/prompt-lab/git-audit/<id>/report.json`；通过时输出源提交号和`git revert --no-edit <提交号>`回退命令，已推送后回退再普通push，避免强推改写历史。

自动审核是结构、范围、语法、程序测试、已知密钥特征等检查，不是独立人工/Claude审查。按AGENTS.md要求，修改prompts.json时需先在Prompt Lab点击“开始自动改写”，用当前配置完成真实Qwen评测，并在结果页对baseline默认正文留下人工pass；脚本核对配置SHA与已记录报告/复核，缺少则拒绝自动提交。语义正确不能用静态检查代替。自动提交不会安装依赖或主动调用模型；检查所需ruff/Node/PowerShell应已就绪。

## 仅使用本次采集区材料（2026-10-12）

prepare_prompt_review.py只读取指定result.json的text/media；菜单、按钮、翻译控件、页脚、同来源同时间重复及父子段重复不作正文，原话和原日期/来源保留。另一个账号的推荐卡片名称不当本账号简介，其他任务/整页body/旧analysis不混入。机器译文标visible_translation，只作转述，不假称发帖原文；“16年”等时间标签作为time_observations保留，不猜具体日期。

每批共享清洗正文与时间元信息，但媒体只传本批实际下载文件；证据ID也仅限这些实际输入。审核页显示原始条数→有效条数、图片/视频就绪比例和缺文件条目；原始text和过滤审计可展开，原件可下载。链接不等于视频文件，不从URL补出画面或语音。

本轮Ray例采用较新c14采集：53原文字清理为28有效条目，18图片+2视频文件组成21就绪批，另2视频仅链接。旧e873和截图里的其他账号任务不合并。原始素材/新审核包仅在本地logs中，未提交；界面检查通过但没有执行Qwen分析/ASR，等用户审核后点击运行。

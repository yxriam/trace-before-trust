# 本地提示词评测：Prompt Lab

模型：Qwen3.5-2B Q8_0；网页与CLI共用评测逻辑。所有请求发往本机，运行记录在忽略的 `logs/prompt-lab/runs/`。支持自动测试、比较和审核后自动改写；不自动替换生产账号提示词。

## 启动

在仓库根目录运行：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/start-prompt-lab.ps1
```

打开 http://127.0.0.1:8016 。模型端口8015，初始上下文32768，单请求串行。当前固定模式默认加载已冻结的真实图文；“重新载入固定图文”不会换为合成文字。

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

1. 默认提示词只在prompts.json/prompt_lab维护；网页管理区保存后刷新载入。用例id与提示词name各自唯一。
2. 输入或导入测试配置。为每例设置input和checks；没有checks显示“未评分”。
3. 图片或视频用media声明，与“本地图片/视频”选中的文件同名。网页把用户选择的文件转为本地data输入；不取远程URL。
4. 设固定temperature、top_p、seed、输出上限、是否思考与重复次数；开始测试。同一用例的不同提示词响应并排显示。
5. 默认看分类依据、中文正文、引用编号及选图/修改原因，英文可展开。要核查时展开“查看全部JSON”看原始输出、输入、检查和thinking；客观通过率不是语义准确率。
6. 手动选择语义通过/失败并写原因，点击“保存复核”。它写独立review.json，不改模型原始响应。
7. 下载JSON、复核记录或打开HTML报告。历史结果不会因为新一轮被覆盖；进程中断的历史只修正展示状态，不覆盖原记录或自动重发。

“停止后续测试”不会立即中断已经提交的模型请求；当前请求结束后不再发剩余请求。每轮最多100次请求，每个媒体最多24MiB，普通用例每例最多8个媒体；select_images为5/6的图片候选池最多64张，运行前选5/6张再输入。采样配置与输出上限均记录；输出截断不算成功。

## 命令行

```powershell
$FixedLab = Get-Content logs/prompt-lab/fixed-input.json -Raw | ConvertFrom-Json
collector/.venv/Scripts/python.exe collector/eval/prompt_lab.py run --suite "logs/prompt-lab/drafts/$($FixedLab.draft_id)/draft.json"
```

返回run id与报告路径。模型离线、运行错误、断言失败均保留；有失败退出1，配置错误不发模型请求。CLI媒体path相对于suite文件所在目录；可显式选用其他本机端口：`--endpoint http://127.0.0.1:8015 --model qwen3.5-2b-prompt-lab`。

配置结构：

```json
{
  "prompts": [{"name": "a", "system": "只输出要求的JSON。"}],
  "cases": [{"id": "example", "input": "输出JSON：value=3。", "checks": [
    {"type": "json"}, {"type": "json_equals", "path": "value", "value": 3}
  ]}],
  "settings": {"temperature": 0, "top_p": 1, "max_tokens": -1, "thinking": false, "repeat": 1, "seed": 42}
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

此前逐媒体审核包保留历史记录。当前Ray例仍用较新c14采集：53原文字→28有效条目，18张已下载图片供选，2个视频可选，另2视频仅链接。当前默认文字基线＋多图用例，视频不必选；运行时先模型选5/6张帖子图片，再一次读取全部清洗文字与这些图片。旧e873和其他账号任务不合并，完整私人素材仅在忽略目录。

## 当前输出长度与多图选择（2026-10-12）

max_tokens=-1为最长：分析、选图和改写提案取消人为1024/2048输出上限；正整数1至32768仍支持。实际模型32K窗口由提示词、文字、图像/视频编码及输出共同占用，模型正常结束或达到边界停止。服务--no-context-shift，不通过丢弃早期输入延长生成。thinking默认关闭；输出越长不代表语义更正确。

select_images:6表示运行时由Qwen根据所有清洗事实及候选帖子来源/配文选5至6张；选择阶段不提供画面，不声称已看图片。关联只用明确帖子/照片ID或配文原文字匹配，主页相同不能证明属于同一帖子，无匹配标unknown。被选图片按顺序附M编号，选图理由和原响应保留；参考及检查答案不送入选择。自动改写只选择一次并冻结，选图也计调用预算。异常编号/格式/截断停止，不用固定照片补足；候选总数不足5时只使用实际可用数量。

视频复选框默认关闭，打开后加入原来的独立视频用例；原音轨不供Qwen，人工转写仍需审核。默认JSON折叠，下载HTML同样是易读正文与原因，原始数据按需展开。原始回答和人工复核分开，不因展示变化修改失败状态。

本轮71项程序测试、页面桌面/移动及JSON按需查看验收通过。真实选图正常选5张并一批传入，未截断；分析回答basis结构错误、unknown分类与正文不一致，语义未通过。失败记录保留，本轮未运行整轮优化/ASR，不把链路成功当作回答质量通过。

## 固定图文与格式阶段（2026-10-13）

用户当前要求先验格式。logs/prompt-lab/fixed-input.json是仅本地的材料指针和SHA；对应审核包的文字、实际图片字节与顺序固定，不写进通用提示词。正常网页加载、重新载入、API以及CLI都核对同一输入；按钮不再意外切到合成全文字。更换图片/文字/检查或关键参数会拒绝；CLI若明确要别的实验可用--experimental-input。默认只一个真实多图用例，未启用视频。MD输入清单是给人看的展示，模型实际读取审核材料与图片字节。

默认structured_output=true，对account_warning用例发送动态JSON Schema：四个顶层字段，basis/zh/en对象数组，每对象仅text/evidence_ids；编号从实际材料取，不预置答案，personal正文1至2段，其他正文为空。Schema约束生成token，不能替代语义审查；最长输出-1仍受32K窗口。结构模式、实际材料指纹和原始响应保存在报告。固定模式只打格式分，引用准确/内容好坏/分类判断本轮不评分。

真实对照：同一5图＋28条文字，旧提示词0/3；简短格式提示词0/3（zh/en仍裸字符串）；同提示词加Schema3/3，随后连续10次10/10格式合格且正常结束。因此保留明确格式提示词和结构约束，不声称仅提示词保证正确。完整结构检查会报告所有字段问题，格式错误可进入改写反馈而不泄漏材料或参考。正文仍易读、JSON按需展开，人评不改变原响应；目前尚未验收内容质量。

格式稳定版和完整实测见specs/prompt-lab-fixed-format.md及change-records/2026-10-13-prompt-lab-fixed-format；私人材料、媒体和模型原文只在忽略日志目录。

## 发布时间与全局证据编号（2026-10-13）

新采集生成持久E_<32位UUID>/M_<32位UUID>，存储引用使用完整ID；页面用display_label便于阅读，展开可复制。独立Prompt Lab自2026-10-14在模型请求边界改为本批E1/M1短编号（见下节），生产账号8002不在本次修改范围。旧E数字/M数字兼容；旧采集导入按任务命名空间确定性迁移并保留legacy_id，重复载入不变。下载素材id/filename仍原值，和evidence_id分开。

date为原始发布时间兼容字段，published_at仅明确带时区datetime/epoch才有；time_label保留相对或原始显示，time_source/time_source_url用于追溯，captured_at为UTC采集时刻。原文事件日期与发表时间分开；没有看见的字段不补。旧配文头部有明确时间且对应唯一时可回补，标caption_header/linked_media来源，不修改原result.json，不拿新采集时刻伪造旧发布时间。

同一28文字/5原图曾发布UUID/时间新版，只有元数据和材料指纹变更，旧审核包/报告保留。当时Schema枚举使用实际全局ID，单独完成3次及正式API1次格式通过。当前短编号版本另做验收，旧记录不替代新版本验收。语义正确仍需另做内容验收。

生产账号接口已同步兼容：AccountFactInput显式保存可空时间、来源、上下文和转载标记；evidence_ids使用共用模式接受UUID与历史E数字，额外未知字段仍拒绝。共用collector/evidence_ids.py由sync-runtime.sh复制到GPU平铺目录。接口接收与元数据传递已用模拟推理验证，实际部署用OpenAPI与SHA核对，没有用新生产模型生成冒充接口验证。

## 模型短编号（2026-10-14）

Prompt Lab保存的审核材料和固定指纹仍使用全局UUID。每次发送时，由prompt_evidence.py按本批材料的固定顺序转换证据引用，E/M分别编号；相同材料得到相同E1/M1，混合历史编号时避开已有短编号。文字引用字段、媒体标签、允许列表、Schema枚举及引用检查统一使用短编号。只移除存储展示字段legacy_id/display_label；事实原文、引语、时间、来源和图片字节保持不变。映射表不发送给模型。

报告的input仍为存储材料；evidence_transport.model_input才是实际发送的文字，model_media_ids为实际媒体标签，id_map为仅本地的短编号→原编号映射。raw_response与text保留模型原始短编号回答；resolved_output另存引用回映的结果，不补写正文或纠正非法编号。默认页面沿用易读标签及可复制UUID，展开全部JSON才查看这些记录。网页、CLI、自动改写及选图共用同一转换；选图先回映到实际媒体后冻结。

同样28文字/5图、同提示词与采样设置，短编号2次直接生成＋1次正式接口均正常结束且格式通过。prompt_tokens从旧长编号11933降至8707（约27%）；其中也包含移除legacy_id/display_label的节省，不宣称全部来自UUID替换。此次只验格式与追溯，内容语义未验收。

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

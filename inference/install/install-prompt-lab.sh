#!/usr/bin/env bash
set -euo pipefail
LAB_ROOT="${PROMPT_LAB_ROOT:-/opt/media-models/prompt-lab}"
PYTHON="${PROMPT_LAB_PYTHON:-/opt/media-models/runtime/bin/python}"
if [ ! -d "$LAB_ROOT" ]; then
  sudo -n install -d -o "$(id -u)" -g "$(id -g)" -m 0755 "$LAB_ROOT"
fi
if [ ! -w "$LAB_ROOT" ]; then
  echo "Prompt Lab directory is not writable: $LAB_ROOT" >&2
  exit 1
fi
if [ ! -d "$LAB_ROOT/llama.cpp/.git" ]; then
  git clone --depth 1 https://github.com/ggml-org/llama.cpp.git "$LAB_ROOT/llama.cpp"
fi
# Freeze the checkout; rerunning the installer does not update its commit.
git -C "$LAB_ROOT/llama.cpp" rev-parse HEAD > "$LAB_ROOT/llama-commit.txt"
cmake -S "$LAB_ROOT/llama.cpp" -B "$LAB_ROOT/build" -DGGML_CUDA=ON -DCMAKE_CUDA_COMPILER=/usr/local/cuda-12.8/bin/nvcc -DCMAKE_CUDA_ARCHITECTURES=120 -DLLAMA_CURL=OFF -DCMAKE_BUILD_TYPE=Release
cmake --build "$LAB_ROOT/build" --target llama-server -j 4
"$PYTHON" - "$LAB_ROOT" <<'PY'
from pathlib import Path
import hashlib,json,sys
from huggingface_hub import HfApi,hf_hub_download
root=Path(sys.argv[1]);repo='unsloth/Qwen3.5-2B-GGUF'
info=HfApi().model_info(repo,files_metadata=True)
items={item.rfilename:item for item in info.siblings}
files=['Qwen3.5-2B-Q8_0.gguf','mmproj-F16.gguf'];rows=[]
for name in files:
    print('Downloading '+name,flush=True)
    path=Path(hf_hub_download(repo,name,revision=info.sha,local_dir=root/'model'))
    digest=hashlib.sha256()
    with path.open('rb') as handle:
        for chunk in iter(lambda:handle.read(8*1024*1024),b''):
            digest.update(chunk)
    sha=digest.hexdigest();expected=items[name].lfs.sha256
    if sha!=expected:
        raise RuntimeError('Downloaded checksum mismatch: '+name)
    rows.append(dict(file=name,sha256=sha,bytes=path.stat().st_size))
manifest=dict(model='Qwen3.5-2B',quantization='Q8_0',publisher=repo,revision=info.sha,files=rows,llama_commit=(root/'llama-commit.txt').read_text().strip())
(root/'install-manifest.json').write_text(json.dumps(manifest,indent=2),encoding='utf-8')
print(json.dumps(manifest),flush=True)
PY
"$LAB_ROOT/build/bin/llama-server" --version

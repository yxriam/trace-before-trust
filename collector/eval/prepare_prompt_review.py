"""Prepare an auditable local anti-fraud draft without invoking any model.

Person-specific materials stay in ignored local logs. Supports any crawl result.
"""
import argparse
import base64
import hashlib
import json
import mimetypes
import os
import subprocess
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
import prompts



def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def uri(path):
    raw = path.read_bytes()
    return 'data:' + (mimetypes.guess_type(path.name)[0] or 'application/octet-stream') + ';base64,' + base64.b64encode(raw).decode()


def ffmpeg_tool(name, args):
    return subprocess.run(['wsl.exe', '-d', 'Ubuntu-22.04', '--', name, *args] if os.name == 'nt' else [name, *args], check=True, capture_output=True, text=True)


def tool_path(path):
    if os.name != 'nt':
        return str(path)
    return subprocess.run(['wsl.exe', '-d', 'Ubuntu-22.04', '--', 'wslpath', '-a', str(path.resolve()).replace('\\', '/')], check=True, capture_output=True, text=True).stdout.strip()


def prepare(source, output, reference=''):
    prompts.lab_config()  # Validate the single config before preparing any files.
    source = Path(source).resolve()
    raw = source.read_bytes()
    crawl = json.loads(raw)
    folder = Path(output) / uuid.uuid4().hex
    folder.mkdir(parents=True, exist_ok=False)
    (folder / 'source-result.json').write_bytes(raw)
    facts = [{'id': f'E{i}', **fact} if isinstance(fact, dict) else {'id': f'E{i}', 'text': str(fact)} for i, fact in enumerate(crawl.get('text', []), 1)]
    inventory, assets = [], []
    for index, media in enumerate(crawl.get('media', []), 1):
        item = dict(media)
        item['evidence_id'] = f'M{index}'
        filename = media.get('filename', '')
        path = (source.parent / filename).resolve()
        if filename and path.parent != source.parent:
            raise ValueError('媒体路径必须在采集结果同一目录')
        item['available'] = bool(filename) and path.is_file()
        if item['available']:
            data = path.read_bytes()
            item['original_sha256'] = sha(data)
            if media.get('sha256') and item['original_sha256'] != media['sha256']:
                raise ValueError('原媒体哈希不匹配：' + filename)
            item['original_data_uri'] = uri(path)
            if media['kind'] in {'image', 'video'}:
                prepared = path
                if media['kind'] == 'video':
                    probe = json.loads(ffmpeg_tool('ffprobe', ['-v', 'error', '-show_entries', 'format=duration:stream=codec_type', '-of', 'json', tool_path(path)]).stdout)
                    item['duration_seconds'] = float(probe['format']['duration'])
                    item['has_audio'] = any(v['codec_type'] == 'audio' for v in probe['streams'])
                    item['audio_status'] = 'not_transcribed' if item['has_audio'] else 'no_audio'
                    prepared = folder / filename
                    ffmpeg_tool('ffmpeg', ['-v', 'error', '-i', tool_path(path), '-vf', 'scale=512:512:force_original_aspect_ratio=decrease:force_divisible_by=2', '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '23', '-an', tool_path(prepared)])
                    item['visual_preparation'] = '全时长缩小至最长边512；模型画面采样1fps；音轨不供Qwen'
                asset = {'type': media['kind'], 'name': filename, 'data_uri': uri(prepared)}
                item['model_sha256'] = sha(prepared.read_bytes())
                assets.append((item['evidence_id'], asset))
        inventory.append(item)
    ids = [v['id'] for v in facts] + [v['evidence_id'] for v in inventory]
    material = {'source_url': crawl.get('source_url'), 'title': crawl.get('title'), 'facts': facts,
                'allowed_evidence_ids': ids, 'media_manifest': [{k: v for k, v in item.items() if k != 'original_data_uri'} for item in inventory],
                'audio_transcripts': [], 'limitations': ['保持原语言和原文字，不修补未确认内容', '缺失时间不补造', '媒体清单不是媒体内容证据', '无转写音轨未理解', '分批同账号材料不能证明跨账号通用性'],
                'warnings': crawl.get('warnings', [])}
    checks = [{'type': 'account_warning', 'values': ids}, {'type': 'quotes', 'sources': [v.get('text', '') for v in facts]}, {'type': 'no_duplicate_paragraphs'}]
    serialized = json.dumps(material, ensure_ascii=False, indent=2)
    cases = [{'id': 'text-only', 'input': serialized, 'media': [], 'checks': checks.copy(), 'notes': '同账号纯文字批；安全参考由编辑准备，非模型输出'}]
    if reference.strip():
        cases[0]['checks'].append({'type': 'similarity', 'reference': reference, 'path': 'zh', 'threshold': .45, 'method': 'lexical'})
    for evidence_id, asset in assets:
        cases.append({'id': 'media-' + evidence_id, 'input': serialized, 'media': [asset], 'checks': checks.copy(), 'notes': '同账号媒体批：' + evidence_id + '；不构成独立账号验证'})
    draft = {'suite': {'cases': cases,
                      'settings': {'temperature': 0, 'top_p': 1, 'max_tokens': 2048, 'thinking': False, 'repeat': 1, 'seed': 42}},
             'optimization': {'seed_name': 'anti-fraud-general', 'max_rounds': 3, 'budget': 100, 'target_score': .6, 'min_delta': .01, 'patience': 2, 'validation_ids': []},
             'review': {'source_file': str(source), 'source_sha256': sha(raw), 'facts': facts, 'media': inventory,
                        'notes': ['完整原采集JSON保存在同目录source-result.json，历史analysis未作为原始事实输入。', '共' + str(len(cases)) + '个分批用例；全部是同一账号，不是独立账号验证。', '参考文字仅用于字面比较，非正确率；语义模型未安装。', '本轮未调用Qwen或ASR，须人工审核后点击开始。']}}
    (folder / 'draft.json').write_text(json.dumps(draft, ensure_ascii=False, indent=2), encoding='utf-8', newline='\n')
    return folder


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, required=True)
    parser.add_argument('--output', type=Path, default=ROOT / 'logs/prompt-lab/drafts')
    parser.add_argument('--reference', type=Path)
    args = parser.parse_args()
    print(prepare(args.source, args.output, args.reference.read_text(encoding='utf-8') if args.reference else ''))

"""Prepare an auditable local anti-fraud draft without invoking any model.

Person-specific materials stay in ignored local logs. Supports any crawl result.
"""
import argparse
import base64
import hashlib
import json
import mimetypes
import os
import re
import subprocess
import sys
import uuid
from datetime import date
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import prompts

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'collector'))
import evidence_ids  # noqa: E402


def post_key(url):
    """Explicit post/photo/video identity only; a profile URL is not a post."""
    parsed = urlsplit(url or '')
    host = (parsed.hostname or '').removeprefix('www.').removeprefix('m.')
    if not host:
        return None
    query = parse_qs(parsed.query)
    for key in ('fbid', 'story_fbid'):
        if query.get(key):
            return host + '/post:' + query[key][0]
    match = re.search(r'/(?:posts|videos)/(\d+)', parsed.path)
    return host + '/post:' + match[1] if match else None


def media_post_links(media, facts):
    key = post_key(media.get('post_url') or media.get('source_url'))
    same_post = [f['id'] for f in facts if key and post_key(f.get('post_url') or f.get('source_url')) == key]
    caption_facts, _ = clean_facts([{'text': media.get('caption', ''), 'context': 'caption'}])
    caption = caption_facts[0]['text'] if caption_facts else ''
    in_caption = [f['id'] for f in facts if len(f['text']) >= 20 and f['text'] in caption]
    return {'post_key': key, 'caption': caption, 'related_fact_ids': list(dict.fromkeys(same_post + in_caption)),
            'link_status': 'explicit_post_source' if same_post else 'caption_overlap' if in_caption else 'unknown'}


def caption_time(media):
    """Old post headers may contain a date; never search the event/body text."""
    if media.get('date') or media.get('time_scope') == 'comment':
        return {}
    caption = media.get('caption', '')
    if '·' not in caption and '\n' not in caption:
        return {}
    header = re.split(r'[·\n]', caption, maxsplit=1)[0]
    match = re.search(r'(\d{4})年(\d{1,2})月(\d{1,2})日', header)
    if not match:
        return {}
    try:
        date(*map(int, match.groups()))
    except ValueError:
        return {}
    return {'date': match[0], 'published_at': None, 'time_label': match[0], 'time_source': 'caption_header',
            'time_source_url': media.get('source_url')}



# Exact standalone controls only; normal post/comment sentences are not keyword-filtered.
UI_LINES = {
    'facebook', '首页', '主页', '菜单', '关于', '简介', '好友', '照片', '图片', '视频',
    '帖子', '全部', '更多', '展开', '查看全部', '查看所有照片', '查看所有视频', '查看全部帖子',
    '添加好友', '加好友', '取消请求', '发消息', '筛选帖子', '隐私政策', '服务条款',
    '广告', '广告偏好', 'ad choices', 'cookie', 'cookies', 'privacy', 'terms', 'more',
    'home', 'about', 'friends', 'photos', 'videos', 'posts', 'add friend', 'message',
    '可能认识', 'people you may know', '签到', 'check-ins', '教育经历', '查看更多教育经历',
    '筛选条件', '照片 查看所有照片', '好友 全部好友', '全部好友', '查看翻译', 'see translation',
    'see all', 'view all', 'see all photos', 'see all videos', 'log in', 'sign up',
}
CONTENT_CONTEXTS = {'post', 'comment', 'caption', 'media_caption', 'description'}
STRONG_UI_LINES = {'查看翻译', 'see translation', '查看更多评论', 'view more comments', '查看原文', '给翻译评分'}


def ui_line(line):
    normalized = re.sub(r'\s+', ' ', line).strip().casefold()
    if normalized in UI_LINES:
        return True
    parts = re.split(r'\s*[·•|]\s*', normalized)
    if len(parts) > 1 and all(part in UI_LINES for part in parts):
        return True
    return bool(re.fullmatch(r'[0-9,.]+\s*(?:万|亿|k|m)?\s*(?:位(?:共同)?好友|个赞|(?:mutual )?friends?|followers|following)', normalized))


def clean_facts(items, source_url=None, namespace=None):
    facts, excluded, seen = [], [], set()
    for index, value in enumerate(items, 1):
        item = dict(value) if isinstance(value, dict) else {'text': str(value)}
        original = str(item.get('text', '')).strip()
        legacy = item.get('legacy_id') or f'E{index}'
        identifier = item['id'] if evidence_ids.is_global(item.get('id'), 'E') else evidence_ids.imported_id(namespace, 'E', legacy) if namespace else legacy
        if namespace or evidence_ids.is_global(identifier):
            item.update(legacy_id=legacy, display_label=item.get('display_label') or '文字证据 ' + str(index))
        is_content = str(item.get('context', '')).casefold() in CONTENT_CONTEXTS
        if source_url and item.get('context') == 'profile_or_page' and item.get('source_url'):
            source = urlsplit(source_url)
            candidate = urlsplit(item['source_url'])
            if (source.netloc, source.path.rstrip('/'), source.query) != (candidate.netloc, candidate.path.rstrip('/'), candidate.query):
                excluded.append({'id': identifier, 'text': original, 'source_url': item.get('source_url'), 'reason': 'other_profile_interface_label'})
                continue
        kept = []
        removed = []
        time_label = None
        for line in original.splitlines():
            normalized = line.strip().casefold()
            relative_time = item.get('context') == 'comment' and re.fullmatch(r'[0-9]{1,3}\s*(?:年|周|天|小时|分钟|[ywdh])(?:前)?', normalized)
            if relative_time:
                time_label = line.strip()
            if not normalized or normalized in STRONG_UI_LINES or relative_time or (not is_content and ui_line(line)):
                removed.append(line)
                continue
            cleaned = re.sub(r'(?:\s*[·•|]\s*(?:查看原文|给翻译评分))+\s*$', '', line)
            cleaned = re.sub(r'((?:…|\.{3}))\s*展开\s*$', r'\1', cleaned)
            if cleaned.strip():
                kept.append(cleaned)
                if re.search(r'[·•|]\s*(?:查看原文|给翻译评分)', line):
                    item['visible_translation'] = True
            if cleaned != line:
                removed.append(line)
        text = '\n'.join(kept)
        key = (text, item.get('source_url'), str(item.get('date')), str(item.get('event_date')), item.get('context'))
        if not text or key in seen:
            excluded.append({'id': identifier, 'text': original, 'source_url': item.get('source_url'),
                             'reason': ('time_label_as_metadata' if time_label else 'empty_or_interface_only') if not text else 'same_source_time_duplicate'})
            continue
        seen.add(key)
        if item.get('id') and item['id'] != identifier:
            item['source_id'] = item['id']
        item.update(id=identifier, text=text)
        if time_label:
            item['visible_time_label'] = time_label
        facts.append(item)
        if text != original:
            excluded.append({'id': identifier, 'text': '\n'.join(removed),
                             'source_url': item.get('source_url'), 'reason': 'interface_lines_removed'})
    # The collector sometimes supplies one full node followed by its child text nodes.
    fragments = set()
    for position, parent in enumerate(facts):
        parent_text = re.sub(r'\s+', '', parent['text'])
        if len(parent_text) < 40:
            continue
        assembled = ''
        children = []
        for child in facts[position + 1:position + 4]:
            if any(child.get(key) != parent.get(key) for key in ('source_url', 'date', 'event_date', 'context', 'author', 'reposted')):
                break
            assembled += re.sub(r'\s+', '', child['text'])
            children.append(child)
            if assembled == parent_text:
                parent['merged_evidence_ids'] = [child['id'] for child in children]
                for child in children:
                    fragments.add(child['id'])
                    excluded.append({'id': child['id'], 'text': child['text'], 'source_url': child.get('source_url'),
                                     'reason': 'fragment_already_in_full_text', 'retained_id': parent['id']})
                break
            if not parent_text.startswith(assembled):
                break
    return [fact for fact in facts if fact['id'] not in fragments], excluded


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
    namespace = crawl.get('collection_id') or (source.parent.name if re.fullmatch(r'[0-9a-f]{32}', source.parent.name) else sha(json.dumps({'source_url': crawl.get('source_url'), 'text': crawl.get('text', []), 'media': crawl.get('media', [])}, sort_keys=True, ensure_ascii=False).encode()))
    folder = Path(output) / uuid.uuid4().hex
    folder.mkdir(parents=True, exist_ok=False)
    (folder / 'source-result.json').write_bytes(raw)
    facts, excluded_text = clean_facts(crawl.get('text', []), crawl.get('source_url'), namespace)
    inventory, assets, seen_media = [], [], set()
    for index, media in enumerate(crawl.get('media', []), 1):
        item = dict(media)
        legacy = item.get('legacy_id') or f'M{index}'
        item['evidence_id'] = media['evidence_id'] if evidence_ids.is_global(media.get('evidence_id'), 'M') else evidence_ids.imported_id(namespace, 'M', legacy)
        item.update(legacy_id=legacy, display_label=media.get('display_label') or '媒体证据 ' + str(index))
        item.update(caption_time(item))
        item.update(media_post_links(media, facts))
        filename = media.get('filename', '')
        path = (source.parent / filename).resolve()
        if filename and path.parent != source.parent:
            raise ValueError('媒体路径必须在采集结果同一目录')
        item['available'] = bool(filename) and path.is_file() and media.get('status') in {None, 'downloaded'}
        item['model_input_status'] = 'pending_file'
        item['model_input_ready'] = False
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
                asset = {'type': media['kind'], 'name': filename, 'data_uri': uri(prepared), 'evidence_id': item['evidence_id']}
                item['model_sha256'] = sha(prepared.read_bytes())
                if item['original_sha256'] not in seen_media:
                    seen_media.add(item['original_sha256'])
                    item['model_input_status'] = 'ready'
                    item['model_input_ready'] = True
                    assets.append((item['evidence_id'], asset))
                else:
                    item['model_input_status'] = 'duplicate_bytes'
        inventory.append(item)
    # Only unambiguous exact caption matches may supply a missing post date.
    for fact in facts:
        if fact.get('date') or fact.get('context') == 'comment':
            continue
        linked = [m for m in inventory if fact['id'] in m.get('related_fact_ids', []) and m.get('date')]
        if len({m['date'] for m in linked}) == 1:
            source_media = linked[0]
            for field in ('date', 'published_at', 'time_label', 'time_source_url'):
                fact[field] = source_media.get(field)
            fact['time_source'] = 'linked_media_' + str(source_media.get('time_source', 'record'))
            fact['time_evidence_id'] = source_media['evidence_id']
    time_observations = [{'id': v['id'], 'legacy_id': next((f'E{i}' for i, item in enumerate(crawl.get('text', []), 1) if item.get('text') == v['text']), None),
                          'label': v['text'], 'source_url': v.get('source_url'), 'absolute_date': None}
                         for v in excluded_text if v['reason'] == 'time_label_as_metadata']
    fact_ids = [fact['id'] for fact in facts] + [v['id'] for v in time_observations]
    common = {'source_url': crawl.get('source_url'), 'facts': facts, 'time_observations': time_observations, 'audio_transcripts': [],
              'limitations': ['仅分析本批facts及实际附带媒体；其他登记链接没有提供文件内容。']}
    cases = []

    def add_case(name, batch=None, select_images=0, optional_video=False):
        batch = batch or []
        media_ids = [identifier for identifier, _ in batch]
        ids = fact_ids + media_ids
        selected = [v for v in inventory if v['evidence_id'] in media_ids]
        fields = ('evidence_id', 'kind', 'source_url', 'date', 'filename', 'has_audio', 'audio_status', 'visual_preparation',
                  'post_key', 'caption', 'related_fact_ids', 'link_status', 'published_at', 'time_label', 'time_source',
                  'time_source_url', 'captured_at', 'display_label', 'post_url', 'legacy_id', 'time_scope')
        manifest = [{k: item[k] for k in fields if k in item} for item in selected]
        material = {**common, 'allowed_evidence_ids': ids, 'media_manifest': manifest}
        checks = [{'type': 'account_warning', 'values': ids}, {'type': 'no_duplicate_paragraphs'}]
        if not batch:
            checks.append({'type': 'quotes', 'sources': [v['text'] for v in facts if not v.get('visible_translation')] + [v['label'] for v in time_observations]})
        cases.append({'id': name, 'input': json.dumps(material, ensure_ascii=False, indent=2),
                      'media': [asset for _, asset in batch], 'checks': checks, 'select_images': select_images,
                      'optional_video': optional_video,
                      'notes': '仅本任务清洗正文' + ('；运行时模型从候选帖子选5/6图，再一次分析' if select_images else '；视频可选' if optional_video else '；不含其他媒体')})

    if facts:
        add_case('text-only')
        if reference.strip():
            cases[0]['checks'].append({'type': 'similarity', 'reference': reference, 'path': 'zh', 'threshold': .45, 'method': 'lexical'})
    pictures = [(i, a) for i, a in assets if a['type'] == 'image']
    if pictures:
        add_case('selected-posts', pictures, select_images=6)
    for evidence_id, asset in assets:
        if asset['type'] == 'video':
            add_case('media-' + evidence_id, [(evidence_id, asset)], optional_video=True)
    if not cases:
        raise ValueError('本次没有有效正文或可读取图片/视频；仅链接不能形成模型输入')
    summary = {'raw_text_items': len(crawl.get('text', [])), 'clean_text_items': len(facts),
               'image_entries': sum(v.get('kind') == 'image' for v in inventory),
               'video_entries': sum(v.get('kind') == 'video' for v in inventory),
               'ready_images': sum(v.get('kind') == 'image' and v['model_input_ready'] for v in inventory),
               'ready_videos': sum(v.get('kind') == 'video' and v['model_input_ready'] for v in inventory),
               'pending_media': sum(not v['model_input_ready'] and v['model_input_status'] != 'duplicate_bytes' for v in inventory)}
    draft = {'suite': {'cases': cases,
                      'settings': {'temperature': 0, 'top_p': 1, 'max_tokens': -1, 'thinking': False, 'repeat': 1, 'seed': 42}},
             'optimization': {'seed_name': 'anti-fraud-general', 'max_rounds': 3, 'budget': 100, 'target_score': .6, 'min_delta': .01, 'patience': 2, 'validation_ids': []},
             'review': {'source_file': str(source), 'source_sha256': sha(raw), 'facts': facts, 'media': inventory,
                        'summary': summary, 'text_filter': excluded_text, 'raw_text': crawl.get('text', []),
                        'notes': ['正文只来自本次采集text标签，清洗排除项仅作审核；原始JSON完整保留，analysis不作事实。', '运行后由Qwen根据帖子文字及来源从' + str(len(pictures)) + '张候选图中选最多6张，一次读取这些图片；关联未知不猜配对。视频默认不参与，可选择启用。', '全部是同一账号，不是独立账号验证；选图固定后才比较提示词。', '仅已下载可读取图片/视频入模，其他条目保留来源和缺文件状态；链接不等于已读取画面。', '本轮未调用Qwen或ASR，须人工审核后点击开始。']}}
    (folder / 'draft.json').write_text(json.dumps(draft, ensure_ascii=False, indent=2), encoding='utf-8', newline='\n')
    return folder


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, required=True)
    parser.add_argument('--output', type=Path, default=ROOT / 'logs/prompt-lab/drafts')
    parser.add_argument('--reference', type=Path)
    args = parser.parse_args()
    print(prepare(args.source, args.output, args.reference.read_text(encoding='utf-8') if args.reference else ''))

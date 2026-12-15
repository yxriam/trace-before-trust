"""Face / voice samples among the collected media (proposal Table 4, S = 3: "clear face or voice sample").

Voice: a downloaded video or audio file whose audio track lasts >= 3 s and is not silent (ffprobe / ffmpeg).
Face: one of the page owner's own photos, >= 200 px on its short side. There is no face detector in the
collector, so this checks ownership and size, not that a face is visible. Results are cached per collection.
"""
import json
import re
import subprocess
import sys
from pathlib import Path

DATA = Path(__file__).resolve().parent / 'crawl-data'
MIN_VOICE_SECONDS, MIN_FACE_PX, SILENT_DB = 3.0, 200, -50.0
CACHE = 'media-samples.json'


def _run(tool, *args):
    """ffprobe/ffmpeg: native on Linux, inside WSL on Windows (same convention as showcase_pipeline)."""
    if sys.platform == 'win32':
        args = [('/mnt/' + a.resolve().drive[0].lower() + a.resolve().as_posix()[2:]) if isinstance(a, Path) else a for a in args]
        command = ['wsl.exe', '-d', 'Ubuntu-22.04', '--exec', tool, *args]
    else:
        command = [tool, *map(str, args)]
    done = subprocess.run(command, capture_output=True, text=True, timeout=60)
    return done.stdout + done.stderr


def probe(path):
    """{'voice_seconds': float, 'short_side': int} for one file; zeros when it cannot be read."""
    try:
        streams = json.loads(_run('ffprobe', '-v', 'error', '-show_entries', 'stream=codec_type,width,height,duration:format=duration',
                                  '-of', 'json', path) or '{}')
        video = next((s for s in streams.get('streams', []) if s.get('codec_type') == 'video'), {})
        audio = next((s for s in streams.get('streams', []) if s.get('codec_type') == 'audio'), None)
        seconds = float((audio or {}).get('duration') or streams.get('format', {}).get('duration') or 0) if audio else 0.0
        if seconds:
            level = re.search(r'mean_volume: (-?[\d.]+) dB', _run('ffmpeg', '-nostdin', '-t', '30', '-i', path, '-vn', '-af', 'volumedetect', '-f', 'null', '-'))
            if not level or float(level.group(1)) < SILENT_DB:
                seconds = 0.0
        return {'voice_seconds': round(seconds, 1), 'short_side': min(int(video.get('width') or 0), int(video.get('height') or 0))}
    except Exception:
        return {'voice_seconds': 0.0, 'short_side': 0}


def find(result, data=DATA, probe=probe):
    """[{id, kind: 'voice'|'face', date, label}] for the owner's own downloaded media; [] when files are not on disk."""
    owner = (result.get('source_url') or '').rstrip('/').rsplit('/', 1)[-1]
    samples, cache, folder = [], None, None
    for item in result.get('media', []):
        match = re.fullmatch(r'/crawl/media/([0-9a-f]{32})/[0-9a-f]{32}', item.get('url') or '')
        if item.get('status') != 'downloaded' or not match or not item.get('filename'):
            continue
        source = item.get('source_url') or ''
        own_photo = item.get('kind') == 'image' and (item.get('owner_photo') or re.search(r'/photo/?\?fbid=|/photos/', source))
        own_clip = item.get('kind') in ('video', 'audio') and owner and source.rstrip('/').endswith(owner)
        path = data / match.group(1) / item['filename']
        if not (own_photo or own_clip) or not path.is_file():
            continue
        if cache is None:
            folder = path.parent
            try:
                cache = json.loads((folder / CACHE).read_text(encoding='utf-8'))
            except (OSError, ValueError):
                cache = {}
        if item['filename'] not in cache:
            cache[item['filename']] = probe(path)
        measured = cache[item['filename']]
        kind = 'voice' if own_clip and measured['voice_seconds'] >= MIN_VOICE_SECONDS else 'face' if own_photo and measured['short_side'] >= MIN_FACE_PX else None
        if kind:
            samples.append({'id': item.get('evidence_id') or item['id'], 'kind': kind, 'date': item.get('date') or '',
                            'label': item.get('display_label') or '', **measured})
    if folder:
        try:
            (folder / CACHE).write_text(json.dumps(cache), encoding='utf-8')
        except OSError:
            pass
    return samples

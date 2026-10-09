"""Build deterministic, synthetic Prompt Lab image/video smoke inputs with FFmpeg.

Run from Windows (existing WSL Ubuntu FFmpeg) or Linux. No personal media.
"""
import hashlib
import json
import os
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
FOLDER = ROOT / 'logs/prompt-lab/fixtures'


def ffmpeg_path(path):
    if os.name == 'nt':
        return subprocess.check_output(['wsl.exe', '-d', 'Ubuntu-22.04', '--', 'wslpath', '-a', path.as_posix()], text=True).strip()
    return str(path)


def run_ffmpeg(arguments, log):
    command = ['wsl.exe', '-d', 'Ubuntu-22.04', '--', 'ffmpeg'] if os.name == 'nt' else ['ffmpeg']
    with log.open('w', encoding='utf-8') as output:
        subprocess.run(command + ['-y'] + arguments, stdout=output, stderr=output, check=True)


def main():
    FOLDER.mkdir(parents=True, exist_ok=True)
    font = '/mnt/c/Windows/Fonts/arialbd.ttf' if os.name == 'nt' else '/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf'
    filters = f'drawtext=fontfile={font}:text=ALPHA:fontcolor=black:fontsize=120:x=140:y=110,drawtext=fontfile={font}:text=731:fontcolor=black:fontsize=120:x=140:y=270'
    run_ffmpeg(['-f', 'lavfi', '-i', 'color=c=white:s=1024x512:r=1', '-vf', filters,
                '-frames:v', '1', ffmpeg_path(FOLDER / 'ocr.png')], FOLDER / 'image-generation.log')
    run_ffmpeg(['-f', 'lavfi', '-i', 'color=c=red:s=320x240:d=1:r=4', '-f', 'lavfi', '-i', 'color=c=blue:s=320x240:d=1:r=4',
                '-filter_complex', '[0:v][1:v]concat=n=2:v=1:a=0[v]', '-map', '[v]', '-c:v', 'libx264',
                '-pix_fmt', 'yuv420p', ffmpeg_path(FOLDER / 'red-blue.mp4')], FOLDER / 'video-generation.log')
    example = json.loads(Path(__file__).with_name('prompt-lab-example.json').read_text(encoding='utf-8'))
    lines = [f'Record {i:04d}: a routine entry describes an ordinary process. No special field is provided in this record.' for i in range(500)]
    lines.insert(251, 'Important recorded field: audit_code=J9-P4. This is the only explicit audit_code value.')
    long = '找到下面文档中唯一明确给出的audit_code值，只输出JSON，唯一字段为audit_code。\n' + '\n'.join(lines)
    cases = [example['cases'][0],
             {'id': 'long-context', 'input': long, 'checks': [{'type': 'json'}, {'type': 'json_equals', 'path': 'audit_code', 'value': 'J9-P4'}], 'notes': '500条固定合成记录，实际token数由usage记录。'},
             {'id': 'image-ocr', 'input': '读取图片中的英文大写单词和数字。只输出JSON，字段label是单词字符串，number是整数。',
              'media': [{'type': 'image', 'path': '../../../logs/prompt-lab/fixtures/ocr.png'}],
              'checks': [{'type': 'json'}, {'type': 'json_equals', 'path': 'label', 'value': 'ALPHA'}, {'type': 'json_equals', 'path': 'number', 'value': 731}], 'notes': 'FFmpeg合成文字图片。'},
             {'id': 'video-order', 'input': '按时间顺序列出视频画面的主要颜色，忽略同色重复帧。只输出JSON，字段colors是数组，颜色使用英文小写名称。',
              'media': [{'type': 'video', 'path': '../../../logs/prompt-lab/fixtures/red-blue.mp4'}],
              'checks': [{'type': 'json'}, {'type': 'json_equals', 'path': 'colors', 'value': ['red', 'blue']}], 'notes': '2秒合成红→蓝视频，无音轨。'}]
    suite = {'prompts': example['prompts'], 'cases': cases, 'settings': example['settings']}
    path = Path(__file__).with_name('prompt-lab-smoke.json')
    path.write_text(json.dumps(suite, ensure_ascii=False, indent=2), encoding='utf-8', newline='\n')
    manifest = {'suite_sha256': hashlib.sha256(path.read_bytes()).hexdigest(), 'model_calls': 8, 'parameters': suite['settings'],
                'fixtures': [{'name': file.name, 'sha256': hashlib.sha256(file.read_bytes()).hexdigest(), 'bytes': file.stat().st_size} for file in [FOLDER / 'ocr.png', FOLDER / 'red-blue.mp4']]}
    (FOLDER / 'input-manifest.json').write_text(json.dumps(manifest, indent=2), encoding='utf-8')
    print(json.dumps(manifest))


if __name__ == '__main__':
    main()

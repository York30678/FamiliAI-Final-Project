"""Check model environments, optionally synthesize a consented profile's demo media."""
import argparse
import json
import platform
from pathlib import Path
import shutil
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def media_probe(path):
    result = subprocess.run([
        'ffprobe', '-v', 'error', '-show_entries', 'format=duration:stream=codec_type',
        '-of', 'json', str(path),
    ], capture_output=True, text=True, check=True, timeout=30)
    return json.loads(result.stdout)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--elder-id', help='Use this existing consented profile for actual inference')
    parser.add_argument('--text', default='您好，今天想和我聊聊這張照片嗎？')
    parser.add_argument('--output', default='runtime/model-check.json')
    parser.add_argument('--list-profiles', action='store_true', help='List local profile IDs for --elder-id')
    args = parser.parse_args()
    # app loads .env before importing torch/model services.
    import app
    from services import data_service, local_image_service, stt_service, tts_service, video_service
    if args.list_profiles:
        print(json.dumps([{'id': item['id'], 'name': item['name']}
                          for item in data_service.load_elders()], ensure_ascii=False, indent=2))
        return 0
    report = {'platform': platform.system(), 'machine': platform.machine(),
              'free_disk_gib': round(shutil.disk_usage(ROOT).free / 1024**3, 1),
              'ffmpeg': bool(shutil.which('ffmpeg')), 'ffprobe': bool(shutil.which('ffprobe')),
              'voice': tts_service.get_status(), 'portrait': video_service.get_status(),
              'image': local_image_service.get_status(), 'speech': stt_service.get_status(),
              'inference': 'not_run'}
    if args.elder_id:
        config = data_service.get_assistant_config(args.elder_id) or {}
        if not (config.get('consent_granted') and config.get('voice_sample_audio_path')
                and config.get('avatar_image_path')):
            parser.error('請先在角色設定取得本人同意，並上傳聲音與肖像。')
        if not report['ffprobe']:
            parser.error('請先安裝包含 ffprobe 的 FFmpeg。')
        if not report['voice']['available'] or not report['portrait']['available']:
            report['inference'] = 'blocked_by_environment'
        else:
            try:
                start = time.monotonic()
                audio = tts_service.generate_voice(args.text, speaker_sample_path=config['voice_sample_audio_path'])
                report['voice_seconds'] = round(time.monotonic() - start, 2)
                if not audio:
                    raise RuntimeError('IndexTTS2 沒有產生音訊，請查看終端機錯誤。')
                report['audio_file'] = str(ROOT / audio.lstrip('/'))
                report['audio_probe'] = media_probe(report['audio_file'])
                if not any(s['codec_type'] == 'audio' for s in report['audio_probe']['streams']):
                    raise RuntimeError('輸出檔沒有音訊軌。')
                start = time.monotonic()
                video = video_service.generate_video(audio, avatar_image_path=config['avatar_image_path'])
                report['portrait_seconds'] = round(time.monotonic() - start, 2)
                if not video:
                    raise RuntimeError('SadTalker 沒有產生影片，請查看終端機錯誤。')
                report['video_file'] = str(ROOT / video.lstrip('/'))
                report['video_probe'] = media_probe(report['video_file'])
                if not {'video', 'audio'} <= {s['codec_type'] for s in report['video_probe']['streams']}:
                    raise RuntimeError('影片缺少影像或音訊軌。')
                report['inference'] = 'passed; human voice/lip-sync review required'
            except Exception as error:
                report['inference'] = 'failed'
                report['error'] = str(error)
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps(report, ensure_ascii=False, indent=2))
    print(f'檢查報告：{output.resolve()}')
    return 0 if (not args.elder_id or report['inference'].startswith('passed')) else 1


if __name__ == '__main__':
    raise SystemExit(main())

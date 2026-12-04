"""Render a reviewed edit list with FFmpeg; no cloud service or ML dependency."""
import argparse
import json
import math
import os
import shutil
import subprocess
import tempfile
from fractions import Fraction
from pathlib import Path

def probe(path):
    return json.loads(subprocess.check_output(['ffprobe','-v','error','-show_format','-show_streams','-of','json',str(path)],encoding='utf-8'))

def display_dimensions(stream):
    rotation=next((x['rotation'] for x in stream.get('side_data_list',[]) if 'rotation' in x),float(stream.get('tags',{}).get('rotate',0)))
    w,h=stream['width'],stream['height']
    return (h,w) if round(abs(rotation))%180==90 else (w,h)

def select_frame_rate(video, requested=None):
    if requested is not None:
        try:
            rate = Fraction(str(requested))
        except (ValueError, ZeroDivisionError):
            rate = 0
        if 1 <= rate <= 120:
            return rate.limit_denominator(100_000)
        raise ValueError('Invalid fps. Choose a value from 1 to 120.')

    rates = {}
    for field in ('avg_frame_rate', 'r_frame_rate'):
        try:
            rate = Fraction(video.get(field, '0'))
        except (TypeError, ValueError, ZeroDivisionError):
            continue
        if 1 <= rate <= 120:
            rates[field] = rate
    average = rates.get('avg_frame_rate')
    nominal = rates.get('r_frame_rate')
    # Prefer the standard rate when the two agree. Variable-rate streams can
    # advertise a nominal rate far higher than their measured average.
    if nominal and (average is None or abs(nominal - average) <= average / 100):
        return nominal
    if average:
        return average
    raise ValueError('Unable to read source frame rate. Specify fps in the edit plan.')

def validate_clips(clips,duration,fps=30,allow_reorder=False):
    if not clips:raise ValueError('The edit list is empty')
    result=[]; previous_end=0
    for clip in clips:
        a,b,speed=float(clip['start']),float(clip['end']),float(clip.get('speed',1))
        if not all(math.isfinite(x) for x in [a,b,speed]):raise ValueError('Non-finite timing')
        if not (0<=a<b<=duration+0.001) or not (0.25<=speed<=4):raise ValueError(f'Invalid range or speed: {clip}')
        if not allow_reorder and a<previous_end-0.001:raise ValueError('Overlapping/reordered source ranges require allow_reorder=true')
        frames=round((b-a)/speed*fps)
        if frames<1:raise ValueError('Clip shorter than one output frame')
        result.append(dict(clip,start=a,end=b,speed=speed,frames=frames))
        previous_end=b
    return result

def short_clip_warnings(clips, durations):
    if len(clips) < 2:
        return []
    warnings = []
    cursor = 0.0
    for index, (clip, seconds) in enumerate(zip(clips, durations), 1):
        duration = round(seconds, 6)
        if duration < 0.5:
            reason = clip.get('intentional_short')
            warnings.append({
                'clip': index,
                'output_start': round(cursor, 6),
                'output_end': round(cursor + seconds, 6),
                'duration': duration,
                'needs_short_clip_review': duration < 0.25 and not (isinstance(reason, str) and reason.strip()),
            })
        cursor += seconds
    return warnings

def require_short_clip_review(plan, warnings):
    if plan.get('review_continuity') is not True:
        return
    pending = [str(item['clip']) for item in warnings if item['needs_short_clip_review']]
    if pending:
        raise ValueError(
            f"Review clips {', '.join(pending)} under 0.25 seconds before delivery. "
            "Adjust their boundaries or record the visual reason in intentional_short."
        )

def atempo(speed):
    filters=[]
    while speed>2:filters.append('atempo=2'); speed/=2
    while speed<0.5:filters.append('atempo=0.5'); speed/=0.5
    return ','.join(filters+[f'atempo={speed:.9f}'])

def run(cmd):subprocess.run(cmd,check=True)

def publish_new(staged, destination):
    """Publish a validated file on the same volume without replacing any file."""
    if os.name == 'nt':
        # Windows rename fails if destination exists; POSIX rename would replace it.
        staged.rename(destination)
    else:
        os.link(staged, destination)
        staged.unlink()

def verify_output(path, width, height, summary, expect_audio):
    actual=probe(path)
    video=next(s for s in actual['streams'] if s['codec_type']=='video')
    if (video['width'],video['height'])!=(width,height):raise RuntimeError('Output dimensions changed unexpectedly')
    if abs(float(actual['format']['duration'])-summary['expected_duration'])>max(0.15,2/summary['fps']):raise RuntimeError('Output duration exceeds tolerance')
    if any(s['codec_type']=='audio' for s in actual['streams']) != expect_audio:raise RuntimeError('Output audio track differs from plan')
    run(['ffmpeg','-v','error','-xerror','-i',str(path),'-f','null','-'])
    return float(actual['format']['duration'])

def publish_result(staged_video, staged_record, target):
    record=target.with_suffix('.edit.json')
    # Publish the record first: an incomplete/unverified MP4 never gets the final name.
    publish_new(staged_record, record)
    try:
        publish_new(staged_video, target)
    except BaseException:
        record.unlink()
        raise

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('plan',type=Path)
    parser.add_argument('--check-only',action='store_true')
    args=parser.parse_args()
    if not shutil.which('ffmpeg') or not shutil.which('ffprobe'):raise SystemExit('Install FFmpeg and ffprobe and add them to PATH')
    plan=json.loads(args.plan.read_text(encoding='utf-8-sig'))
    base=args.plan.resolve().parent
    source=Path(plan['source']); source=source if source.is_absolute() else base/source
    target=Path(plan['output']); target=target if target.is_absolute() else base/target
    if source.resolve()==target.resolve():raise ValueError('Output must differ from source')
    if target.exists():raise FileExistsError(f'Choose a new output name: {target}')
    if target.with_suffix('.edit.json').exists():raise FileExistsError(f'Edit record already exists: {target.with_suffix(".edit.json")}')
    info=probe(source); video=next(x for x in info['streams'] if x['codec_type']=='video')
    has_audio=any(x['codec_type']=='audio' for x in info['streams'])
    duration=float(info['format']['duration'])
    frame_rate = select_frame_rate(video, plan.get('fps'))
    fps = float(frame_rate)
    clips=validate_clips(plan['clips'],duration,fps,plan.get('allow_reorder',False))
    warnings = short_clip_warnings(clips, (clip['frames'] / fps for clip in clips))
    color=plan.get('color_mode','sdr'); audio=plan.get('audio','keep')
    if color not in ['sdr','preserve-hdr'] or audio not in ['keep','mute']:raise ValueError('Unsupported color/audio mode')
    transfer=video.get('color_transfer'); hdr=transfer in ['arib-std-b67','smpte2084']
    if color=='preserve-hdr' and not hdr:raise ValueError('Source is not identified as supported HLG/PQ HDR')
    w,h=display_dimensions(video)
    summary={'source':str(source),'output':str(target),'dimensions':[w,h],'fps':fps,'expected_duration':sum(c['frames'] for c in clips)/fps,'clips':clips,'color_mode':color,'source_transfer':transfer,'audio':audio,'dolby_vision':'dynamic metadata not retained when re-encoding'}
    summary['short_clip_warnings'] = warnings
    if 'review_continuity' in plan:
        summary['review_continuity'] = plan['review_continuity']
    print(json.dumps(summary,ensure_ascii=False,indent=2),flush=True)
    if args.check_only:return
    require_short_clip_review(plan, warnings)
    target.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='roughcut-',dir=target.parent) as tmp:
        temp=Path(tmp)
        for index,clip in enumerate(clips):
            vf=f"setpts=(PTS-STARTPTS)/{clip['speed']},fps={frame_rate}"
            encoding=['-c:v','libx264','-preset','fast','-crf','18','-threads','4']
            colors=['-color_primaries','bt709','-color_trc','bt709','-colorspace','bt709']
            if hdr and color=='sdr':
                vf+=',zscale=t=linear:npl=100,format=gbrpf32le,zscale=p=bt709,tonemap=tonemap=mobius:desat=0,zscale=t=bt709:m=bt709:r=tv'
            if color=='preserve-hdr':
                vf+=',format=yuv420p10le'
                encoding=['-c:v','libx265','-preset','fast','-crf','20','-x265-params',f'pools=4:frame-threads=2:log-level=error:colorprim=bt2020:transfer={transfer}:colormatrix=bt2020nc','-tag:v','hvc1']
                colors=['-color_primaries','bt2020','-color_trc',transfer,'-colorspace','bt2020nc']
            else:vf+=',format=yuv420p'
            # Per-part VIDEO ONLY. AAC per part adds encoder padding and accumulates gaps.
            run(['ffmpeg','-v','error','-n','-ss',str(clip['start']),'-t',str(clip['end']-clip['start']),'-i',str(source),'-map','0:v:0','-an','-vf',vf,'-frames:v',str(clip['frames']),*encoding,*colors,'-metadata:s:v:0','rotate=0',str(temp/f'part{index:03}.mp4')])
            print(f'Rendered {index+1}/{len(clips)}',flush=True)
        listing=temp/'concat.txt'
        listing.write_text(''.join(f"file 'part{i:03}.mp4'\n" for i in range(len(clips))),encoding='utf-8')
        inputs=['-f','concat','-safe','0','-i',str(listing)]
        sound=['-an']
        if has_audio and audio=='keep':
            chains=[]
            for i,c in enumerate(clips):
                chains.append(f"[0:a:0]atrim=start={c['start']}:end={c['end']},asetpts=PTS-STARTPTS,{atempo(c['speed'])},apad,atrim=duration={c['frames']/fps}[a{i}]")
            chains.append(''.join(f'[a{i}]' for i in range(len(clips)))+f'concat=n={len(clips)}:v=0:a=1[out]')
            graph=temp/'audio.txt'; graph.write_text(';'.join(chains),encoding='utf-8')
            wav=temp/'audio.wav'
            run(['ffmpeg','-v','error','-n','-i',str(source),'-filter_complex',';'.join(chains),'-map','[out]','-ar','48000','-c:a','pcm_s16le',str(wav)])
            inputs+=['-i',str(wav)]
            sound=['-map','0:v:0','-map','1:a:0','-c:a','aac','-b:a','192k','-shortest']
        staged_video=temp/'verified.mp4'
        run(['ffmpeg','-v','error','-n',*inputs,'-c:v','copy',*sound,'-movflags','+faststart',str(staged_video)])
        summary['actual_duration']=verify_output(staged_video,w,h,summary,has_audio and audio=='keep')
        staged_record=temp/'verified.edit.json'
        staged_record.write_text(json.dumps(summary,ensure_ascii=False,indent=2),encoding='utf-8')
        publish_result(staged_video,staged_record,target)
    print('VERIFIED',target,flush=True)

if __name__=='__main__':main()

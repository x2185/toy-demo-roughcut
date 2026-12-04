# 本地执行

Python3.10+，ffmpeg/ffprobe（libx264；HDR另需libx265；HDR→SDR需zscale、tonemap）。联系表用Pillow，缺失时`python -m pip install pillow`。无需其他剪辑项目或额外模型API。

首次安装、切换Python或遇到工具错误时运行 `python scripts/check_environment.py`，分别报告普通SDR、HDR转SDR和HDR输出能力；`--mode hdr-to-sdr`或`--mode preserve-hdr`可核对当前素材所需模式，缺项返回非零。检查只读、不下载安装，也不等同于真实素材已渲染成功。使用检查时同一个Python执行观察脚本。

## 观察

`python scripts/inspect_video.py "源.mp4" "观察目录" --step 2`

候选切点加密：`--start 12 --end 15 --step 0.1`。联系表时间是近似采样网格，不是自动检测的精确源帧。

疑似一闪或连续两刀时，对较短的窗口使用 `--start 7.6 --end 8.2 --every-frame`，保留连续解码帧，标签是窗口内的帧序号。

## 计划

UTF-8 JSON，相对路径以计划文件目录为基准，区间是**原素材秒数**：

```json
{
  "source": "D:/素材/玩具.mp4",
  "output": "D:/输出/玩具_粗剪_4K.mp4",
  "review_continuity": true,
  "color_mode": "sdr",
  "audio": "keep",
  "clips": [
    {"start": 3.2, "end": 6.7, "speed": 1.35, "reason": "完整保留慢对位并局部提速"},
    {"start": 6.7, "end": 10.1, "speed": 1, "reason": "原速展示入槽和锁定结果"}
  ]
}
```

这两段在源片的6.7秒相接。需要局部提速时，把完整源区间写进 `start`、`end`，再设置大于1的 `speed`。根据实际画面选择区间和速度。用 `--check-only` 核对原速与变速的交界、区间和时长。

省略 `fps` 时按原片的标称帧率或测得的平均帧率选择输出帧率。显式指定可用数字或 `"30000/1001"` 这类分数。可变帧率源需要核对节奏，当前 MP4 渲染为固定帧率。`color_mode=preserve-hdr`保留HLG/PQ；默认sdr正确映射HDR。无音轨源正常输出无音轨；静音用`audio=mute`。

默认不允许重排重叠；用户授权时设`allow_reorder=true`。输出必须不存在。速度支持0.25–4×，这是工具范围，不是推荐范围。

## 执行与验收

`python scripts/render_edit.py "计划.json" --check-only`

预检输出 `short_clip_warnings`。核对不足0.5秒的片段和两端接点。新清单设 `review_continuity=true`，生成时会拦截不足0.25秒且未注明 `intentional_short` 视觉理由的片段。用 [接点复核方法](cut-review.md) 决定调整时间或确认保留，旧清单仍可直接读取。

`python scripts/render_edit.py "计划.json"`

分段视频不带AAC，原声按同区间处理成连续音轨后一次编码，避免逐段AAC填充拖长。先在输出目录下的独立临时目录渲染，核对尺寸、时长、音轨及全片解码后，再以正式文件名交付MP4和`.edit.json`，不覆盖原片或已有文件。失败不会把未验收视频留作正式成片；仍需查看动作及切点。两份文件不是跨文件事务，异常断电可能只留下记录文件，不能据此认定已有成片。

MP4 的技术校验通过后，用 [成片接点证据](cut-review.md#为成片生成切点证据) 复核动作和剪辑接法。需要修改时用新输出名渲染，核对受影响的接点和展示结果。

HLG/PQ重编码不保留杜比视界动态元数据，也不是无损复制。SDR用H.264，HDR用HEVC10-bit。没有HDR信息不能硬标HDR。

失败时不要静默降1080p、改标签或丢声音。缺滤镜/编码器就说明缺项并解决。Windows沙箱临时目录写入被拒时按宿主权限流程重试，不改全局安全设置。已有成片使用新文件名再渲染，不覆盖。

脚本不自动识别动作、不生成字幕/音乐/特效。工具验证通过不代表风格获人工认可；听审能力缺失时如实注明。

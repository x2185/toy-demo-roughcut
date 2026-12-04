# 交付可编辑的剪映草稿

需要去剪映调整切点时，交付新草稿。每段引用完整原素材的源时间范围，可恢复预先删去的前后画面。已有成片对应的 `.edit.json` 可直接复用。若只有压平的 MP4，先寻找原片和保留区间。

在能读取本地视频的会话中使用 `ffprobe` 和 `pyJianYingDraft==0.3.1`。本机记忆目录的 `jianying-python.txt` 可提供 Python 路径，`jianying-local.json` 可提供 `app`、`drafts_root` 和 `content_file`。优先用这些已保存的本机值。缺依赖时在独立虚拟环境安装该固定版本。换电脑或剪映更换草稿目录时，从该机剪映全局设置读取实际位置。

```powershell
& "实际的python.exe路径" "技能目录/scripts/write_jianying_draft.py" "剪辑清单.json" `
  --drafts-root "实际的剪映草稿目录" --name "产品名_粗剪_v1"
```

输入同 [本地执行](execution.md) 的 `source`、`clips`、`fps` 与 `audio` 字段。仅生成草稿时 `output` 可省略。新计划设 `"review_continuity": true`。先运行同一脚本并传入计划路径和 `--check-only`，查看短段及其成片位置，再按 [接点复核方法](cut-review.md) 处理。源在微信缓存或临时目录时，加 `--copy-source`，在草稿内保留一份完整原片供后续拉长切点。素材已在固定位置时直接引用。每次用新名称生成，便于保留人工修改。

脚本会保存 `roughcut.edit.json`。根据本机配置传 `--content-file`。若只要求保存草稿文件，用指定的输出目录。需要进剪映微调时，把草稿写进剪映的本机草稿目录，使用下文的打开命令。

只交草稿时，按剪映主轨的实际切点复看两边动作。有该草稿的同版本预览或导出 MP4 时，按 [成片接点证据](cut-review.md#为成片生成切点证据) 传入 `--draft-content`，用目标时间范围定位接点。微调之后用新的草稿与对应导出一起复核。

## 打开时间线与导出

应用未运行时，先启动本机剪映。使用同一 Python 调用 `scripts/control_jianying.py`，通过上游的 `JianyingController` 和 Windows UI Automation 操作指定名称的草稿。

导出参数按草稿尺寸、帧率和剪映实际支持的选项设置。下面的导出命令以4K/30fps草稿为例。

```powershell
& "实际的python.exe路径" "技能目录/scripts/control_jianying.py" open --name "产品名_粗剪_v1"
& "实际的python.exe路径" "技能目录/scripts/control_jianying.py" export --name "产品名_粗剪_v1" --output "实际的输出目录/产品名.mp4" --res 4K --fps 30
```

默认打开新草稿后交给用户微调。用户要求导出时才执行第二条，规格按用户要求填写。仅请求打开或导出既有草稿时，直接按草稿名称调用。格式与色彩以剪映的工程设置为准。按现有约定直接尝试调用，遇到控件错误或超时，保留草稿并说明实际状态。

底层使用 [pyJianYingDraft](https://github.com/GuanYixuan/pyJianYingDraft) 的[窗口控制器](https://github.com/GuanYixuan/pyJianYingDraft/blob/0.3.1/pyJianYingDraft/jianying_controller.py)。上游控制器面向旧版剪映控件，本机当前按可调用假设接入 11.9.3。

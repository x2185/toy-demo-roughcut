# 玩具实拍视频粗剪

供 Codex 使用的玩具实拍粗剪技能。提供素材路径和要求，由 Codex 观察画面、选择剪辑区间，再通过本机 FFmpeg 输出视频。

适用于玩具演示、开箱、装配及其他新类型玩具。根据操作关系和可见结果判断取舍，不固定30秒、统一倍速或特定品类分镜。经验来自八组前后对照，未验证所有玩具类型的效果。

## 通过 Codex 安装

复制下面的指令给本机 Codex。

```text
请在GitHub精确定位并核对这个项目，然后下载并安装为我的个人技能：
仓库：https://github.com/x2185/toy-demo-roughcut
所有者：x2185
仓库名：toy-demo-roughcut
分支：main
技能子目录：toy-demo-roughcut

请核对所有者、仓库名及该子目录的SKILL.md，避免下载同名项目。
安装完整技能目录，用实际剪辑的Python运行 scripts/check_environment.py，检查Python、Pillow、FFmpeg和所需编码器及滤镜。
如果已安装，请先备份再更新，保留local-memory-location.txt和本机记忆。
安装完成后，请读取技能内 references/first-use.md，主动给我简短入门提示。
```

Codex 按仓库链接定位并安装。每台电脑安装一次，之后在新对话直接调用技能。

MP4 流程使用本机 Python 3.10+、FFmpeg 和 ffprobe，观察和复核图另需 Pillow。可编辑草稿使用 Windows 剪映专业版和 `pyJianYingDraft==0.3.1`。画面分析由当前 Codex 会话完成，无需额外模型 API Key。

如果要复查环境，直接请 Codex 用实际剪辑的 Python 运行技能内的 `scripts/check_environment.py`。

## 日常使用

```text
使用 $toy-demo-roughcut 粗剪 D:\素材\玩具.mp4。
删除多余动作，保留关键操作、原声和原生分辨率，成片另存。
```

可加“全程原速”“保留HDR”或参考片路径。默认保留构图与展示顺序，不新增字幕、配乐、特效。HDR源默认正确转换SDR；4K源保持原生尺寸。

需要在剪映里调整切点时，在要求里加“输出可编辑的剪映草稿”。Codex 会把选好的片段按源时间排进剪映主轨，并尝试打开时间线。需要交成片时，可以再要求从剪映导出。该模式使用本机 Python、`pyJianYingDraft` 和 Windows UI Automation。[用法说明](toy-demo-roughcut/references/jianying-draft.md)

“帮我检查这条成片的跳切和闪动”可以单独触发评审。按成片剪辑清单定位切点，只有 MP4 时扫描相邻帧找疑点，并生成带时间码的连续帧、音频波形和可循环复看的短窗。[成片复核](toy-demo-roughcut/references/cut-review.md#为成片生成切点证据)

分类、复核和经验记录在当前任务中自动处理。反馈可直接说“第二版第8秒多留一点回弹”。本机记忆按适用范围积累，不自动共享，不随仓库更新上传；没有后台常驻学习程序。

成片先在独立临时目录生成，通过尺寸、时长、音轨和全片解码检查后才交付正式MP4及同名 `.edit.json`。渲染或验收失败不交付未完成视频；用新的版本文件名重试，已有文件不会覆盖。

## 更新技能

带 `release.json` 的版本会在每个新对话首次调用时，由Codex尝试检查上游并按流程更新。检查失败继续使用本地版；本地有修改冲突时保留现有文件并提示。仓库更新不会在未调用技能时后台推送到电脑。

需要主动更新时，把这段指令发给 Codex。

```text
请从 https://github.com/x2185/toy-demo-roughcut 的 main 分支下载最新版，
用仓库中的 toy-demo-roughcut 子目录更新我的个人技能。
更新前先备份旧版，保留 local-memory-location.txt 和本机记忆。
```

发布者改动技能文件后，须同步更新 `release.json` 的版本和文件哈希。[更新流程](toy-demo-roughcut/references/updates.md)

## 文件

- `toy-demo-roughcut/`：完整技能、经验参考与执行脚本。
- `docs/玩具实拍视频粗剪使用手册.docx`：给同事的Word手册。
- `docs/使用说明.md`：安装与使用说明。

原视频、研究帧、本机偏好、反馈和机器路径配置均不在仓库中。首次使用及新玩法仍需人工复核关键动作和实际效果。

## 安装完成后的提示

安装方Codex应读取技能中的references/first-use.md，主动提供调用示例、素材归档建议、首版检查重点及反馈方法，无需用户逐条确认。若安装时未执行，首次调用技能时会按本机标记补充提示。此功能由Codex读取指令执行，不是安装后自动弹窗；常规升级不重复整套介绍。

# 奶蛙桌宠的代码与媒体来源

奶蛙及衍生素材源自开源社区，与原 IP『奶龙』著作权方无官方关联，仅限校园非营利学习交流使用。

[逐文件清单](asset-manifest.json)记录原始与产物 SHA-256、字节数。转码资源另有来源路径、固定 Git 修订、署名、许可依据与处理步骤；所有播放均使用本地文件。

## 经典动作与原声音频

握石竹（yugh6）的 449 张经典 PNG 共 25,013,314 字节，及配套动作数据、大笑原声取自既有离线版本 `553afb87508d3b05cda3af935616ed00e94dd3e4`。经典帧和 5 个原声音频保持原字节。形象来源方要求分享时注明作者与项目地址，短视频发布需联系作者。头像 `portrait.webp` 裁去 `frog/idle.png` 的透明边距，用于前端与 Android 图标。两端头像字节一致。许可核对版本 `72c763fe1349fb08a06f976e1709f4f5f80e09c7`。[yugh6/Naiwa](https://github.com/yugh6/Naiwa) · [PolyForm Noncommercial 1.0.0 全文](NAIWA-LICENCE.txt)

| 本地文件 | 来源仓库与文件 | 许可边界 |
| --- | --- | --- |
| `audio/frog-original-laugh.wav` | yugh6/Naiwa · `原版笑声.wav` | PolyForm Noncommercial 1.0.0，署名握石竹 |
| `audio/frog-andi.mp3` | lin-alg/NaiLoong · `assets/audio/andi.mp3` | 见下方奶-hub 语音说明 |
| `audio/frog-hello.mp3` | lin-alg/NaiLoong · `assets/audio/hola_ganbadie.mp3` | 奶-hub 语音说明 |
| `audio/frog-gajiaosai.mp3` | lin-alg/NaiLoong · `assets/audio/gajiaosai.mp3` | 奶-hub 语音说明 |
| `audio/frog-gagadilashui.mp3` | lin-alg/NaiLoong · `assets/audio/gagadilashui.mp3` | 奶-hub 语音说明 |
| `audio/frog-dupu.mp3` | lin-alg/NaiLoong · `assets/audio/dupu.mp3` | 奶-hub 语音说明 |

奶-hub 的五段语音与固定版本的源文件逐字节相同。`frog-dupu.mp3` 复用本地调研包《小蛙助手_口袋伙伴_B_20261029》。作者 linalg 将 MIT 用于代码，并另列自带图片的署名条件。语音的独立再分发许可未见说明。[原始语音目录](https://github.com/lin-alg/NaiLoong/tree/3365e2775bd75ef4c2eb31296ef39097dbab01de/assets/audio) · [作者使用说明](https://github.com/lin-alg/NaiLoong/blob/3365e2775bd75ef4c2eb31296ef39097dbab01de/README.md)

## 新增静帧、造型和客串

精选图片均为静态 WebP。上游有些动作标签与画面不同，表中用途按实际画面核对。下表中的素材仓为 [Nailong-Studio/NaiWa-Wallpaper 固定版本](https://github.com/Nailong-Studio/NaiWa-Wallpaper/tree/ebfa08985edda8dd6b54ebdc2119d99ea868354d)，各文件的 `.txt` 台账和原作者路径见清单。

| 本地文件 | 原始画面 / 原作者 | 使用依据 |
| --- | --- | --- |
| `states/think.webp` | 桌宠「张望-04」，托腮思考 · linalg | 素材仓 MIT 台账；奶-hub 自带图片要求署名 |
| `states/confused.webp` | 桌宠「思考-03」，摊手疑问 · linalg | 同上 |
| `states/celebrate.webp`、`states/sleep.webp` | 「胜利欢呼」「打盹」· Ti / TarelX/Milk-Frog | MIT，作者明确覆盖角色与动画 |
| `states/eat.webp` | 「捧炸鸡」· 66970010-boop/frog-miner | MIT，提交方注明原美术作者 |
| `skins/scholar.webp`、`skins/slacker.webp` | 「学生」「双份薯条」· 66970010-boop/frog-miner | 同上 |
| `skins/coder.webp` | 双手操作键盘和鼠标，按原项目 HTML 的顺序合成 1 张动作底图与 5 张原始面部图层 · Yellow Jelly BongoCat Contributors | [原项目及 MIT 许可](https://github.com/woainiunai/milk-frog-desktoppet/tree/ce0b21224d4f1b7908ff2acd5be6c0ccca11292e) |
| `skins/masterpiece.webp` | 戴珍珠耳环的少女 · nit5607/naiwa-art-style | 素材仓 `classic/` 的逐件 MIT 台账 |
| `cameos/egg.webp` | 「立绘-奶蛋」· linalg | 素材仓 MIT 台账；奶-hub 自带图片要求署名 |
| `cameos/mouse.webp` | NaiShu Waves Hello · musemantic/NaiLoong 自带的 `assets/memes/naiwa_0262.png` | [Naiwa Hub 条目及权利说明](https://naiwahub.com/memes/github-naiwa-14e2c6ea1742)与[原仓自带图片署名使用条款](https://github.com/musemantic/NaiLoong/blob/8d6b2febb30a7ffe9e9ea67bc42760a72dff4f1e/README.md) |

## 互动短声与客串

| 本地文件（`audio/`） | 来源仓库与文件 | 许可边界 |
| --- | --- | --- |
| `naiwa-send-crawl.mp3` | DevourerM/dsh-naiwa-theme · `assets/naiwa-send-crawl.mp3` | 网络视频剪辑，插件 MIT 仅覆盖代码 |
| `naiwa-complete-laugh.mp3` | DevourerM/dsh-naiwa-theme · `assets/naiwa-complete-laugh.mp3` | 网络视频剪辑，插件 MIT 仅覆盖代码 |
| `clip-02.mp3` | gezi-wen/dsh-naiwa-laugh · `assets/clip-02.mp3`，取 0.00–1.62 秒 | 源视频 BV1JT496HEYN，录音再分发许可未明 |
| `clip-03.mp3` | gezi-wen/dsh-naiwa-laugh · `assets/clip-03.mp3`，取 2.46–结尾（约 3.84 秒） | 源视频 BV1JT496HEYN，录音再分发许可未明 |
| `clip-04.mp3` | gezi-wen/dsh-naiwa-laugh · `assets/clip-04.mp3`，取 0.00–0.90 秒 | 源视频 BV1JT496HEYN，录音再分发许可未明 |
| `clip-05.mp3` | gezi-wen/dsh-naiwa-laugh · `assets/clip-05.mp3`，取 0.42–1.27 秒 | 源视频 BV1JT496HEYN，录音再分发许可未明 |
| `clip-13.mp3` | gezi-wen/dsh-naiwa-laugh · `assets/clip-13.mp3`，取 1.92–3.24 秒 | 源视频 BV1JT496HEYN，录音再分发许可未明 |
| `andy-v3.mp3` | sdjasj/naiwa-arcade · `assets/voices/andy-v3.mp3`，奶史_《选择奶蛙还是奶蛋？》 | BV1WGGN6XE2U 的第三方录音，无单独开放再分发授权记录 |
| `kakatte.mp3` | sdjasj/naiwa-arcade · `assets/voices/kakatte.mp3`，一个大的日《【不知火舞】原版语音纯享版》 | BV1UiXpBrEwH 的第三方录音，无单独开放再分发授权记录 |
| `desktop-laugh.wav` | Nailong-Studio/NaiWa-Wallpaper · `audio/奶蛙-桌宠笑声.wav`，原作者 liaosongjie | MIT，桌宠原创音效，附署名与许可文本 |
| `mouse.ogg` | Calinou/kenney-interface-sounds · `addons/kenney_interface_sounds/scratch_002.wav`，作者 Kenney | CC0 1.0，单声道 22.05 kHz Vorbis，音量系数 0.55 |

gezi-wen 的仓库采用 MIT，上游将五个片段的原始音轨标为同一 B 站视频。本项目按节拍截取，并在首尾加 12 毫秒与 45 毫秒淡入淡出。`clip-04` 和 `clip-13` 的原录音有重合，轻跳选用开头，摇摆选用后段。`naiwa-main` 与完成笑声的起句重合，未另行收录。[gezi-wen 的音频来源](https://github.com/gezi-wen/dsh-naiwa-laugh/blob/0f46a254495537d0cce21f7a730c57c6a02b727a/README.md) · [源视频](https://www.bilibili.com/video/BV1JT496HEYN/)

DevourerM 对代码与网络视频素材分别声明了权利范围。sdjasj 按视频列出两句的上传者与切点。[DevourerM 素材声明](https://github.com/DevourerM/dsh-naiwa-theme/blob/e25421d9247aceecdc97852091991708a5897df0/ASSETS_NOTICE.md) · [sdjasj 短语音来源](https://github.com/sdjasj/naiwa-arcade/blob/07399da4f9360ce6cf816c3c69dad3fdb4261ad1/docs/voice-sources.md)

桌宠短笑使用素材仓的单声道 WAV 原件（1.8 秒）。奶鼠客串使用 Kenney 原文件的本地轻量转码。[桌宠笑声逐件许可台账](https://github.com/Nailong-Studio/NaiWa-Wallpaper/blob/ebfa08985edda8dd6b54ebdc2119d99ea868354d/audio/奶蛙-桌宠笑声.wav.txt) · [Kenney CC0 许可](https://github.com/Calinou/kenney-interface-sounds/blob/4596a49eaf5a533948d49a47467f606bcdea70ff/addons/kenney_interface_sounds/LICENSE.txt)

## 运动算法、图标与 MIT 许可

iloveqjh 的 `HeadPressMotion.cs`、`Animation.cs`、`Painter.cs` 与 `PetForm.cs` 提供按头弹簧、肚子像素变形和脚底锚点的算法依据。菜单使用 Lucide 图标。[运动算法源代码](https://github.com/iloveqjh/naiwa-companion) · [图标许可](ICONS-LICENSE.txt)

MIT License

Copyright (c) 2026 iloveqjh
Copyright (c) 2026 Morningstar202604
Copyright (c) 2026 linalg
Copyright (c) 2026 Ti
Copyright (c) 2026 66970010-boop (original author of frog-miner)
Copyright (c) 2026 junjunya2020 (frog-miner-plus modifications)
Copyright (c) 2026 nit5607
Copyright (c) 2026 Codex Voice Input contributors
Copyright (c) 2026 dsh-naiwa-laugh contributors
Copyright (c) 2026 Yellow Jelly BongoCat Contributors

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.

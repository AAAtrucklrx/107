# 第三方代码与素材说明

本地核查日期：2026-10-29。此文件随正式前端保存；下表资源路径相对于 `naiwa/` 目录。

## 奶蛙桌宠运动算法（MIT）

- 原作者：iloveqjh
- 来源：https://github.com/iloveqjh/naiwa-companion
- 实际阅读：`src/HeadPressMotion.cs`、`src/Animation.cs`、`src/Painter.cs`、`src/PetForm.cs`、`LICENSE`、`NOTICE.md`。
- `motion-math.js` 将按头弹簧积分、肚子阻尼回弹、视线指数平滑与局部反向像素采样改写为 JavaScript；`actor.js` 采用脚底锚点与按头缩放关系。网页的暂停、音频授权、有限帧缓存及其他动作调度为本模块实现。
- `PetForm.cs` 用于理解头部手势、躺姿和唤醒行为；不执行或打包其 Windows 可执行程序、桌面 API 或网络功能。
- 按头弹起后未使用主题反应、爬行或额外动作帧。本模块不声称本地已有这些主题资源。

MIT License

Copyright (c) 2026 iloveqjh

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

## 经典奶蛙原图、动作帧与声音

代码的 MIT 许可不涵盖角色素材。原素材来自用户本地已有的 yugh6（握石竹）/Naiwa 素材及声音档案，详细来源和原文件校验记录保留在本地预览目录 `调研/小蛙助手_口袋伙伴_B_20261029/ASSETS.md` 与该目录的 `assets/manifest.json`。

- 原角色项目：https://github.com/yugh6/Naiwa
- 素材档案原版本记录：`553afb87508d3b05cda3af935616ed00e94dd3e4`；2026-10-29 核查源码版本 `72c763fe1349fb08a06f976e1709f4f5f80e09c7` 提供 PolyForm Noncommercial 1.0.0，全文随包保留为 `NAIWA-LICENCE.txt`。
- 原项目声明分享需注明作者及项目地址；短视频公开发布需联系作者取得许可。原版角色及其衍生素材的权利不因程序开源而转移。
- 本轮不改写、重采样、抠图或替换磁盘上的 PNG。程序变形仅发生在浏览器显示时；角色保持原黄身绿眼造型。

## 互动原声音频来源

五段声音均从用户已有的本地素材及批准预览原字节复制，不合成、不裁剪、不重采样；逐文件 SHA-256 与源字节一致性记录见 `asset-manifest.json`。原始笑声继续匹配完整大笑动作，未用其他版本的笑声替换。

| 应用内文件 | 本地原文件 / 来源 | 原素材清单文字 |
| --- | --- | --- |
| `audio/frog-original-laugh.wav` | yugh6/Naiwa：`原版笑声.wav` | 原版笑声 |
| `audio/frog-andi.mp3` | lin-alg/NaiLoong：`assets/audio/andi.mp3` | 奶蛋：安迪 |
| `audio/frog-hello.mp3` | lin-alg/NaiLoong：`assets/audio/hola_ganbadie.mp3` | Hola~ 嘎巴跌！ |
| `audio/frog-gajiaosai.mp3` | lin-alg/NaiLoong：`assets/audio/gajiaosai.mp3` | 嘎脚塞！ |
| `audio/frog-gagadilashui.mp3` | lin-alg/NaiLoong：`assets/audio/gagadilashui.mp3` | 嘎嘎滴啦水~ |

后四段来自本地奶-hub 源码档案 [lin-alg/NaiLoong](https://github.com/lin-alg/NaiLoong)。1.2.3 按用户要求，将戳肚子音效替换为 `data/naidan/voice.json` 中奶蛋的“安迪”原声，移除原“嘟噗”与 1.2.2 的合成 pop；只借用声音，应用角色仍只有奶蛙。其余短语音属于 `data/naiwa/voice.json`。网站代码的 MIT 许可不作为角色音频权利的授权依据，保留各原始来源和角色权利声明。

## 本版动作来源

| 动作 | 实际实现 |
| --- | --- |
| 眨眼 blink | `frog/blink/0/00…06.png` 原始 7 帧 |
| 看看你 look | `frog/look/00…10.png` 原始转眼帧正反播放 |
| 戳肚子 poke | 原 `hover.png` 与局部肚子像素变形 |
| 大笑 laugh / 躺着 lying | 原 `laugh/0000…0421.png` 全 422 帧；末帧原样保留 |
| 按头 headpress | 原待机图 + MIT 弹簧、脚底锚点缩放；无新增反应视频 |
| 轻跳 hop / 摇摆 sway | 原待机图 + 轻位移、旋转及缩放 |
| 思考 think | 原待机图 + 小幅倾身、原眼部局部视线变化 |
| 睡觉 sleep | 原 `blink/0/03.png` 闭眼帧，保持至唤醒 |
| 开心 celebrate / 疑惑 confused | 原待机图 + 程序轻跳或左右倾身、局部视线变化 |

只有眨眼、转眼、大笑和闭眼图来自原始动作帧；其他命名描述本模块的程序动作，不代表取得了新的官方动画或主题资源。

## 图标

桌宠菜单图标来自已有 Lucide，ISC 及部分 Feather MIT 声明全文见 `ICONS-LICENSE.txt`。

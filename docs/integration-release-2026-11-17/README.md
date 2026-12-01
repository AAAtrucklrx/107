# 1.3.15 前端与学校恢复整合构建

2026-11-17（Asia/Shanghai）。产物：[xiaowa-1.3.15-release.apk](../../mobile/artifacts/xiaowa-1.3.15-release.apk) · [SHA-256校验文件](../../mobile/artifacts/xiaowa-1.3.15-release.apk.sha256)。包名 `cn.xiaowo.app`，versionName **1.3.15**，versionCode **24**，48,191,193字节。

SHA-256：`0cf477ab2861e332a26f34e84c998cd16cecd4d8642f9b7c414475c3efb4ab34`。

## 实际源码与整合范围

分支 `chore/project-baseline-20261116`，基准提交 `edd5c5a7e7a5098563fbeae0e9edc94f4bd74cfc`。**该提交加工作区修改才是本包源码，不能仅检出HEAD重建本包。** 仓库只有一个注册worktree。前端与自动恢复最新实现均在本工作区；其他本地分支是9–10月的旧实现，未发现需从它们补入的本轮改动，没有盲目合并旧树。分支事实见 `branches.json`。

- 前端：`App.tsx`悬浮通知；`YoungCard.tsx`、`young-overview.css`和`CampusWorkspace.tsx`活动概览连续长页、真实学时扇面、评分柱条、兴趣及活动分类；`wallpaper.css`、`tokens.css`等统一学业/服务/活动/我的透明材质；`PetControls.tsx`系统式偏好开关；`AcademicWorkspace.tsx`课程提醒；学业与服务标题/筛选随整页滚动。沿用最后确认的视觉方向，不新增设计或业务规则。
- 恢复：`mobile/src/login/controller.ts`统一冷启动、回前台、联网、学校401/409和定时检查；`frontend/src/lib/{mobile,api}.ts`与`SessionProvider.tsx`接线和缓存；`token.ts`取消时持久化回滚；`SchoolBrowserSession`、`SchoolAutofillState`、原生桥与`school_autofill.js`提前监听、先填后交、一次提交。
- 当前确认规则来自 `school-comparison-2026-11-17/README.md`顶部：先复用Cookie，无密码不阻止Cookie恢复；实际密码表单才需本机授权且账号匹配。人工入口允许一次提交，失败或取消后重开仅填不再自动交。关闭自动登录取消旧任务并删除密码，后续Cookie复用仍允许。未实现且本轮未加入跨进程持久失败标记。
- 本轮新增一个整合回归测试，覆盖活动详情弹层、筛选、滚动在同账号恢复中保持，恢复后详情更新且请求去重。除版本和说明外没有额外修改产品实现，也没有把未验收需求标为完成。其他既有后端改动保留，没有部署。

## 兼容性与验证

| 验证 | 本次结果 |
|---|---|
| 前端全量 Vitest | 54文件 / 645项通过；包含App路由/草稿/聊天保持、恢复与授权竞态、数据刷新和原生脚本DOM回归 |
| 后端全量 pytest | 2024项通过，151.15秒；清理代理变量 |
| Android JVM | 58项通过，0失败/错误/跳过；`--rerun-tasks`实际执行72个任务 |
| 隔离设备测试源码 | `:credential-vault-test:compileDebugAndroidTestJavaWithJavac`成功；未执行设备测试 |
| 构建配置 | 3项通过 |
| TypeScript / Vite / CSS | 正式mobile-release构建成功；4样式表 / 20条玻璃样式及WebKit回退检查通过 |
| Gradle release / R8 / lintVital | 成功，保留既有flatDir配置警告，无阻塞错误 |
| 外置素材 | `runtime-assets-20261116.json`对应543项全部匹配，恢复0项 |
| APK资源 | 537项前端dist文件逐字节一致；452 PNG、1 GIF、56字体、4 MP3、1 WAV；原生填充脚本与当前源码一致 |
| 包体 | 包名、1.3.15/code24、不可调试、签名、16KB zipalign均通过 |
| 旧产物保护 | 构建前记录的29个旧APK哈希全部保持；没有覆盖通用旧APK文件名 |

恢复检查覆盖单飞、监听销毁、30/60秒有限重试、验证码/错误凭据/无密码人工入口、后台/断网取消、退出/切号晚到结果、关闭授权期间令牌持久化等。恢复保持`phase=ready`及相同owner，不重新挂载聊天或工作区；主动切号仍按既有规则隔离个人缓存。真实页面和缓存的组合回归验证活动弹层保持；这不是Android系统焦点/软键盘的真机证明。

日志、`native-test-summary.json`、`validation.json`、`apk-signature.txt`、`apk-badging.txt`与`apk-manifest.txt`保存在本目录。可从仓库根执行 `python3 docs/integration-release-2026-11-17/verify_apk.py` 复核包体、当前源码、前端dist和旧APK哈希。

## 正式服务与调试隔离

APK API固定为 `https://xn--fiqy8y78zk5k.com/api/v1`。对公网只做GET与OPTIONS：live/ready为200，production配置启用mobile_session_v2，demo_reset_enabled=false，无凭据访问mobile/session正确返回401，手机Origin预检通过。只读SSH核对移动认证、学业、活动、学校重连、session_ctx和main共6个文件，SHA-256与本地一致，见 `server-contract-hashes.json`。未发现需要配套部署后端的依赖；没有服务器写入或重启。

最终JS无本地HTTP调试地址、预览包名、HMR入口或合成测试账号/数据标记；APK不含测试模块、数据库、密钥、签名文件、源码map。Capacitor配置关闭日志、WebView调试、mixed content与明文连接，未设置server.url。`https://localhost`是打包WebView的本地资源Origin，不是远程API。源码保留旧正式IP常量仅用于已确认的凭据/缓存命名空间迁移，实际请求使用正式域名。现有演示兼容分支不是正式环境可用入口，生产配置与原生登录页均不提供演示登录。

资源检查最初使用“只允许dist+metadata”的假设，发现Capacitor自动加入两份空Cordova兼容文件；已核对CLI `createEmptyCordovaJS`及旧版包一致，验证改为精确允许且断言为空。素材格式按本项目实际PNG/GIF/MP3/WAV核验，不沿用其他项目WebP/Ogg格式假设。未因此改动应用或素材。

## 签名、升级和真机边界

证书SHA-256：`d69536a1eb923ef1bdec984c3c7db74ea9688113c169998f78e2df44b5b12a1d`，与1.3.14一致。沿用本机已有证书（证书DN为Android Debug，是历史安装身份）；APK自身为不可调试的release/R8构建，没有创建或替换签名。

包名相同、签名相同、code24高于code23，**支持对同签名旧版本覆盖升级，无需卸载或清数据**。本轮没有实际安装，因此不宣称已现场证明升级后数据保留。此前独立调试包和35项隔离WebView测试只是历史记录，不能算本版验收。

本版未进行真机/模拟器安装、真实学校Cookie过期重登、验证码/短信、错误真实凭据、切网、WebView/Keystore/Binder时序、软键盘/系统返回或多机型验收。自动化通过不保证学校服务永久有效；请直接覆盖安装后按这些场景验收。本轮没有清除任何手机数据、部署服务器、对外发布或Git提交/推送。

## 可追溯材料

`source-provenance.json`记录基准提交、分支、实际修改文件哈希、源码快照及素材归档版本；`build-input-sha256.json`记录311个构建相关源码文件，构建前后匹配；`working-tree.patch`保留相对HEAD的现有差异；`bundled-assets-sha256.json`记录最终包内前端逐文件哈希。初始状态与差异也保留在本目录，便于区分本轮新增版本/测试/文档与已有工作。

源码快照位于 `mobile/artifacts/xiaowa-1.3.15-build-source.tar.gz`，包含前端/原生/控制器构建源码、依赖声明、补充未提交Python源码、差异和素材清单；不含密钥、用户数据、node_modules或外置二进制素材。重建仍需相同外置包 `xiaowo-runtime-assets-20261116.tar.gz`（SHA-256 `7a6ff0ce6c0fb010a3b765333ccdb78e9c05a9e8ca9d76f349600e9ff33d0766`）。

构建使用本机JDK21、Android SDK/build-tools35.0.0，先 `XIAOWO_MOBILE_API_BASE=https://xn--fiqy8y78zk5k.com/api/v1 node mobile/scripts/build.mjs release --sync-only`，再 `mobile/android/gradlew -p mobile/android --no-daemon :app:assembleRelease`，以既有密钥签名到新的版本文件。选择分步构建是为保留旧通用APK文件，未更改构建脚本。

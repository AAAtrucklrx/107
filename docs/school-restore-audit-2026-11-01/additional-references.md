# 补充参考：XDYou 衍生项目与科大官方认证协议

调研日期：2026-11-01。本轮仅阅读公开源码/文档，无学校账号登录或生产变更。

## 广西大学适配项目（补充，不冒充西电上游）

仓库：[GaleBird/traintime-pda-gxu](https://github.com/GaleBird/traintime-pda-gxu)，公开描述为广西大学研究生校园应用；属于 XDYou 相关衍生项目，不是西安电子科技大学上游。通过 GitHub API 核对默认分支 main，当前 commit 为 `b96750f8fbd04c8b321e6d9e53a553eba3b792d6`（2026-10-09）。

### 实际源码证据

- [SecureCookieStorage](https://github.com/GaleBird/traintime-pda-gxu/blob/b96750f8fbd04c8b321e6d9e53a553eba3b792d6/lib/repository/security/secure_cookie_storage.dart#L11)：实现 cookie_jar Storage；41–49 行通过 appSecureStorage 读写，59–71 行按 namespace 删除 Cookie 与旧文件目录。
- [app_secure_storage.dart](https://github.com/GaleBird/traintime-pda-gxu/blob/b96750f8fbd04c8b321e6d9e53a553eba3b792d6/lib/repository/security/app_secure_storage.dart)：实际使用 flutter_secure_storage；iOS/macOS 配置不跨设备同步。
- [GxuCASession](https://github.com/GaleBird/traintime-pda-gxu/blob/b96750f8fbd04c8b321e6d9e53a553eba3b792d6/lib/repository/gxu_ids/gxu_ca_session.dart#L19)：使用锁及 PersistCookieJar(persistSession: true)，Cookie 存储接上安全存储。75–89 行先验证现有会话，失效时若没有账号密码则提示重新登录；203–211、325–328 行检查门户内容特征，不仅看 HTTP 200。
- [GxuScoreSession](https://github.com/GaleBird/traintime-pda-gxu/blob/b96750f8fbd04c8b321e6d9e53a553eba3b792d6/lib/repository/gxu_ids/gxu_score_session.dart#L89)：读取缓存，新鲜且非强制刷新则返回；远端成功后更新缓存，远端失败可回退已有数据；成绩缓存使用 SecureFileStore。此处不考察/采用其自动评教功能。

### 对小蛙的启发与边界

1. **持久化和过期判断是两件事。** persistSession 允许会话跨进程恢复，不会延长学校服务端有效期。小蛙已有 Keystore token 与服务器加密 Cookie，不需要为此新增手机长期 Cookie 副本。
2. **借鉴统一存储接口，而非照搬存储地点。** 在小蛙服务器集中处理规范化、旋转、原子写入和撤销，把各请求散落的导出行为收拢。
3. **有效登录需有业务响应证据。** 在确认科大接口实际契约后验证菜单/身份数据；不能把登录 HTML 的 200 当成功，也不能把所有 302 当过期。
4. **缓存失败不覆盖好数据。** 保留上一份可用记录，页面显示缓存更新时间和同步失败原因；不要用失败的空列表替换已有课表/成绩。
5. 不照搬其账号密码自动提交、自定义 UA、无界重定向 while 循环等做法；这些不符合小蛙当前约定，也不是稳定恢复所必需。
6. 不能照搬旧明文 Cookie 迁移的异常处理：该源码在迁移 catch 中仍删除旧目录（117–125 行），可能损失唯一旧副本。小蛙迁移应先完整验证新加密记录，再原子替换，失败保留可恢复的旧加密记录。

## 科大官方认证文档：对长期方案的新信息

直接阅读了 [官方开发者手册](https://id.ustc.edu.cn/doc/developer/) 与 [认证系统说明](https://id.ustc.edu.cn/doc/)。文档说明底层为 RG-SourceID，同时对外兼容 CAS 3.0，并公开 OAuth2/OIDC 接口；因此不能把“不是 Apereo CAS 产品”理解为“不支持 CAS 协议”。

与当前小蛙相关的已证实事实：

- 已有 OAuth2 授权码与 OIDC 接口说明，移动 App 要申请接入。
- 文档写明：当前不支持不在校内部署且域名不属于 ustc.edu.cn 的校外应用对接；小蛙现有部署不能据此假定已具备官方客户端资质。
- 文档展示的 token 交换需要 client_id/client_secret，未说明 PKCE 或 refresh_token 能力；未出现不等于服务器一定不支持，需校方确认。
- OAuth/OIDC 的 profile 接口用于身份属性。文档不证明该 token 可以直接访问教务课表、成绩或 Young 数据。
- CAS service ticket 一次验证后失效，且与指定 service 绑定。可以共享一次恢复完成后的有效会话状态，不能把同一个 ticket 链接交给多个请求消费。

**长期建议（不是本次修复前提）：** 通过校方确认接入资格、原生 App PKCE/回调方式、续期机制，以及教务/Young 的业务数据授权。获批且满足这些条件后，按原始目标用 AppAuth + PKCE 实施官方授权迁移；client_secret 不放 APK。无法取得业务数据授权时，不能宣称仅替换登录就能废弃全部学校 Cookie 逻辑。

上述是来源事实及由其得到的设计判断，不是对现有账号或学校风控机制的实测结论。本轮没有联系学校、申请客户端或更改任何配置。

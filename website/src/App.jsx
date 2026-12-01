import { useEffect, useRef, useState } from 'react';
import { ArrowDown, ArrowUpRight, CaretDown, Check, Copy, DownloadSimple, MagnifyingGlassPlus, List, X, BookOpen, ArrowRight } from '@phosphor-icons/react';
import QRCode from 'qrcode';
import filing from '../content/filing.json';
import resources from '../content/resources.json';
import privacy from '../content/privacy-summary.json';
import support from '../content/support.json';
import guide from '../content/guide.md?raw';
import changelog from '../content/changelog.md?raw';
import { resolveDownload } from './download.js';
import { ScreenshotGallery } from './ScreenshotGallery.jsx';
import { KnowledgeSection } from './KnowledgeSection.jsx';

const features = [
  { id: 'chat', label: '校园问答', title: <>校园里的问题，<br />和小蛙聊聊。</>, description: '问选课、查流程，也能直接问明天上什么课。', note: '回答可展开查询过程与来源，重要信息请结合原始资料核对。', image: 'demo-v2/chat-schedule-answer.webp', alt: '小蛙助手 App 界面演示：明日课程问答与时间地点摘要，数据为虚拟示例' },
  { id: 'academic', label: '学业信息', title: <>课表、成绩，<br />一眼看清。</>, description: '从每日课表到成绩统计，再到培养方案与学分进度。', note: '学业信息需登录校园账号；页面会标明数据与缓存状态。', image: 'demo-v2/academic-overview.webp', alt: '小蛙助手 App 界面演示：整周课表、课程时间和地点，数据为虚拟示例' },
  { id: 'services', label: '校园服务', title: <>校园服务，<br />随手就找到。</>, description: '教务、图书馆、校园卡和常用工具，集中在一个入口。', note: '部分服务会打开相应页面，办理要求以服务方说明为准。', image: 'demo-v2/services-home.webp', alt: '小蛙助手 App 界面演示：校园服务目录，数据为虚拟示例' },
  { id: 'activities', label: '校园活动', title: <>五育进度，<br />心里有数。</>, description: '查看学时分布，按分类发现校园活动。', note: '连接青春科大后查看个人概览，活动详情以相应通知为准。', image: 'demo-v2/activities-overview.webp', alt: '小蛙助手 App 界面演示：学时分布和五育评分，数据为虚拟示例' },
];

function Asset({ src, alt, noRetry = false, ...props }) {
  const [failed, setFailed] = useState(false);
  useEffect(() => setFailed(false), [src]);
  return failed ? <div className="asset-error" role="status">图片暂时未能加载。{!noRetry && <button onClick={() => setFailed(false)}>重新加载</button>}</div> : <img src={src} alt={alt} onError={() => setFailed(true)} {...props} />;
}

function RichText({ text }) {
  const inline = (line) => line.split(/(\*\*[^*]+\*\*)/g).map((part, i) => part.startsWith('**') ? <strong key={i}>{part.slice(2, -2)}</strong> : part);
  return <div className="document-prose">{text.split('\n\n').map((part, i) => {
    if (part.startsWith('### ')) return <h3 key={i}>{part.slice(4)}</h3>;
    if (part.startsWith('## ')) return <h2 key={i}>{part.slice(3)}</h2>;
    if (part.startsWith('# ')) return <p className="document-intro" key={i}>{part.slice(2)}</p>;
    if (part.startsWith('- ')) return <ul key={i}>{part.split('\n').map((line, j) => <li key={j}>{inline(line.replace(/^- /, ''))}</li>)}</ul>;
    return <p key={i}>{inline(part)}</p>;
  })}</div>;
}

function Modal({ value, close }) {
  const ref = useRef(null);
  useEffect(() => {
    const dialog = ref.current;
    const focused = document.activeElement;
    dialog.showModal();
    const oldOverflow = document.body.style.overflow;
    document.body.style.overflow = 'hidden';
    return () => { dialog.close(); document.body.style.overflow = oldOverflow; if (focused instanceof HTMLElement && focused.isConnected) focused.focus(); };
  }, []);
  return <dialog ref={ref} className={`modal ${value.image ? 'image-modal' : ''}`} onCancel={(event) => { event.preventDefault(); close(); }} onClick={(event) => { if (event.target === ref.current) close(); }} aria-labelledby="dialog-title">
    <div className="modal-head"><h2 id="dialog-title">{value.title}</h2><button className="icon-button" onClick={close} aria-label="关闭弹窗" autoFocus><X size={24} /></button></div>
    <div className="modal-body">{value.image ? <><Asset src={`/assets/${value.image}`} alt={value.alt} /><p className="caption">{value.caption}</p></> : value.content}</div>
  </dialog>;
}

export function App() {
  const [active, setActive] = useState('academic');
  const [menu, setMenu] = useState(false);
  const [modal, setModal] = useState(null);
  const [localStatus, setLocalStatus] = useState(undefined);
  const [copyState, setCopyState] = useState('');
  const [qr, setQr] = useState(null);
  const [retry, setRetry] = useState(0);
  const feature = features.find((item) => item.id === active);
  const menuRef = useRef(null);
  const menuButtonRef = useRef(null);
  const download = resolveDownload(resources, { dev: import.meta.env.DEV, hostname: window.location.hostname, localStatus });

  useEffect(() => {
    if (!import.meta.env.DEV || resources.apk.publiclyApproved) return;
    const controller = new AbortController();
    fetch('/__local-downloads/status', { signal: controller.signal }).then((response) => response.ok ? response.json() : { available: false }).then(setLocalStatus).catch((error) => { if (error.name !== 'AbortError') setLocalStatus({ available: false }); });
    return () => controller.abort();
  }, [retry]);
  useEffect(() => {
    let current = true;
    if (download.isPublic && download.available) QRCode.toDataURL(download.href, { margin: 2, width: 180, color: { dark: '#073b50', light: '#ffffff' } }).then((result) => { if (current) setQr(result); }).catch(() => { if (current) setQr(null); });
    else setQr(null);
    return () => { current = false; };
  }, [download.href, download.isPublic, download.available]);
  useEffect(() => {
    if (!menu) return;
    const handleKey = (event) => { if (event.key === 'Escape') { setMenu(false); menuButtonRef.current?.focus(); } };
    const outside = (event) => { if (!menuRef.current?.contains(event.target) && !menuButtonRef.current?.contains(event.target)) setMenu(false); };
    document.addEventListener('keydown', handleKey); document.addEventListener('pointerdown', outside);
    return () => { document.removeEventListener('keydown', handleKey); document.removeEventListener('pointerdown', outside); };
  }, [menu]);
  useEffect(() => { if (!copyState) return; const timer = setTimeout(() => setCopyState(''), 3000); return () => clearTimeout(timer); }, [copyState]);

  const openGuide = () => { if (menu) menuButtonRef.current?.focus(); setMenu(false); setModal({ title: '使用指南', content: <RichText text={guide} /> }); };
  const showPrivacy = () => setModal({ title: '隐私说明', content: <div className="document-prose"><p>{privacy.intro}</p><p className="document-notice">{privacy.notice}</p>{privacy.sections.map((section) => <section key={section.id}><h3>{section.title}</h3><p>{section.body}</p>{section.links?.map((link) => <p key={link.url}><a href={link.url} target="_blank" rel="noreferrer">{link.label}</a></p>)}</section>)}{privacy.formalPolicyUrl && <p><a href={privacy.formalPolicyUrl}>打开完整隐私说明页面</a></p>}</div> });
  const tabKey = (event, index) => {
    let next;
    if (event.key === 'ArrowRight') next = (index + 1) % features.length;
    if (event.key === 'ArrowLeft') next = (index + features.length - 1) % features.length;
    if (event.key === 'Home') next = 0;
    if (event.key === 'End') next = features.length - 1;
    if (next !== undefined) { event.preventDefault(); setActive(features[next].id); document.getElementById(`tab-${features[next].id}`)?.focus(); }
  };
  const copyHash = async () => { try { await navigator.clipboard.writeText(resources.apk.sha256); setCopyState('校验值已复制'); } catch { setCopyState('无法自动复制，请长按或选中下方校验值。'); } };

  return <>
    <a className="skip-link" href="#features">跳到功能介绍</a>
    <main id="top">
      <section className="hero" aria-labelledby="hero-title">
        <picture className="hero-scene"><source media="(max-width: 600px)" srcSet="/assets/campus-640.webp 640w, /assets/campus-960.webp 960w" sizes="100vw" /><img src="/assets/campus-1600.webp" width="1600" height="1200" alt="校园晴空下，奶蛙伙伴们围在 I 爱科大的立体字前合影" fetchPriority="high" /></picture>
        <header className="site-header">
          <a className="wordmark" href="#top" aria-label="小蛙助手首页">小蛙助手</a>
          <nav className="desktop-nav" aria-label="主导航"><a href="#features">功能</a><a href="#knowledge">知识库</a><a href="#screenshots">界面图集</a><button onClick={openGuide}>使用指南</button><a className="button button-small" href="#download">下载 Android APK <ArrowUpRight size={18} /></a></nav>
          <button ref={menuButtonRef} className="icon-button menu-toggle" aria-label={menu ? '关闭菜单' : '打开菜单'} aria-expanded={menu} aria-controls="mobile-menu" onClick={() => setMenu(!menu)}>{menu ? <X size={26} /> : <List size={26} />}</button>
          {menu && <nav ref={menuRef} id="mobile-menu" className="mobile-menu glass" aria-label="手机导航"><a href="#features" onClick={() => setMenu(false)}>功能介绍<ArrowDown size={18} /></a><a href="#knowledge" onClick={() => setMenu(false)}>校园知识库<BookOpen size={18} /></a><a href="#screenshots" onClick={() => setMenu(false)}>界面图集<MagnifyingGlassPlus size={18} /></a><button onClick={openGuide}>使用指南<BookOpen size={18} /></button><a href="#download" onClick={() => setMenu(false)}>下载 Android APK<DownloadSimple size={18} /></a></nav>}
        </header>
        <div className="hero-heading"><p>让校园日常，轻松一点。</p><h1 id="hero-title"><span>小蛙</span><span>助手</span></h1></div>
        <div className="hero-dock glass"><span className="dock-summary">问答 · 课表 · 校园服务</span><span className="dock-divider" aria-hidden="true" /><a className="button" href="#download">下载 Android APK <ArrowDown size={22} /></a><a className="explore" href="#features">向下探索 <CaretDown size={18} /></a></div>
      </section>

      <div className="scenic-content">
        <div className="scenic-backdrop" aria-hidden="true" />
        <section id="features" className="feature-panel glass section-width" aria-label="小蛙的功能">
          <div className="feature-tabs" role="tablist" aria-label="查看功能">{features.map((item, index) => <button id={`tab-${item.id}`} key={item.id} role="tab" aria-selected={active === item.id} aria-controls={`panel-${item.id}`} tabIndex={active === item.id ? 0 : -1} onClick={() => setActive(item.id)} onKeyDown={(event) => tabKey(event, index)}>{item.label}</button>)}</div>
          <div className="feature-copy" id={`panel-${active}`} role="tabpanel" aria-labelledby={`tab-${active}`} tabIndex={0}><h2>{feature.title}</h2><p className="feature-description">{feature.description}</p><p className="muted">{feature.note}</p>{active === 'academic' && <button className="text-button extra-preview" onClick={() => setModal({ title: '成绩统计', image: 'demo-v2/academic-grade-stats.webp', alt: '小蛙助手 App 界面演示：成绩与学分统计，数据为虚拟示例', caption: 'App界面演示 · 数据为虚拟示例' })}>也看看成绩统计 <ArrowRight size={18} /></button>}</div>
          <figure className="app-preview"><button className="screenshot-button" onClick={() => setModal({ title: `${feature.label}界面`, image: feature.image, alt: feature.alt, caption: 'App界面演示 · 数据为虚拟示例' })} aria-label={`放大${feature.label}界面`}><Asset noRetry src={`/assets/${feature.image}`} width="780" height="1597" alt={feature.alt} loading="lazy" /><span className="zoom-hint"><MagnifyingGlassPlus size={17} /> 放大查看</span></button><figcaption>App界面演示 · 数据为虚拟示例</figcaption></figure>
        </section>

        <KnowledgeSection />
        <ScreenshotGallery onOpen={(item) => setModal({ title: item.title, image: item.image, alt: item.alt, caption: `${item.description} · App界面演示 · 数据为虚拟示例` })} />

        <section className="companion section-width" aria-labelledby="companion-title"><div className="companion-art"><Asset src="/assets/naiwa-idle.png" alt="黄色奶蛙伙伴" width="288" height="368" loading="lazy" /></div><div><p className="section-kicker">忙里偷闲，也有小蛙。</p><h2 id="companion-title">办正事，也陪你<br />放松一小会儿。</h2><p>戳戳肚子、摸摸脑袋，和奶蛙打个招呼。<br className="desktop-only" />学习和生活之间，留一点轻松。</p><button className="text-button" onClick={() => setModal({ title: '和奶蛙玩一会儿', content: <div className="document-prose"><p>在 App 顶栏点击「奶蛙」，或打开「我的 → 奶蛙桌宠」，就能找到互动菜单。</p><ul><li>拖动、按头、戳肚子或双击大笑。</li><li>按自己的习惯选择互动声效和减少动画。</li><li>想专心时，可以随时收起，再召回奶蛙。</li></ul><p>奶蛙在小蛙助手 App 内陪伴你。</p></div> })}>看看怎么互动 <ArrowUpRight size={18} /></button></div></section>

        <section id="download" className="download-panel glass section-width" aria-labelledby="download-title"><div className="download-intro"><p className="section-kicker">把小蛙带在身边</p><h2 id="download-title">下一段校园日常，<br />一起出发。</h2><p>小蛙助手 · Android 客户端</p><div className="release-meta"><span>v{resources.apk.version}</span><span>{resources.apk.sizeLabel}</span><span>{resources.app.platformLabel}</span></div><p className="release-date">构建日期 {resources.apk.builtOn} <span>· {download.isPublic ? '正式下载' : '本地候选版'}</span></p><div className="download-action">{download.available ? <a className="button" href={download.href} download={resources.apk.fileName}>{download.label}<DownloadSimple size={22} /></a> : <button className="button" disabled>{download.label}<DownloadSimple size={22} /></button>}{qr && <img className="qr-code" src={qr} alt="手机扫描二维码下载同一版本 APK" width="120" height="120" />}</div><p className="download-note" role="status">{download.note}</p>{import.meta.env.DEV && !download.available && localStatus && <button className="text-button" onClick={() => { setLocalStatus(undefined); setRetry(retry + 1); }}>重新检查下载文件</button>}{!download.isPublic && <p className="local-note">当前预览的安装包仅在本机可下载。正式地址确认后提供手机扫码下载。</p>}<details className="checksum"><summary>查看 SHA-256 校验值<CaretDown size={16} /></summary><code>{resources.apk.sha256}</code><button className="text-button" onClick={copyHash}>{copyState === '校验值已复制' ? <Check size={17} /> : <Copy size={17} />}{copyState || '复制校验值'}</button></details></div><div className="download-docs"><h3>从这里开始</h3><button className="resource-link" onClick={openGuide}><span><strong>使用指南</strong><small>安装、登录与日常使用</small></span><ArrowUpRight size={24} /></button><button className="resource-link" onClick={() => setModal({ title: '更新说明', content: <RichText text={changelog} /> })}><span><strong>更新说明</strong><small>了解 {resources.apk.version} 的变化</small></span><ArrowUpRight size={24} /></button><button className="resource-link" onClick={showPrivacy}><span><strong>隐私与数据</strong><small>了解登录、缓存与删除</small></span><ArrowUpRight size={24} /></button><p className="install-note">更新时直接打开新版 APK 即可。<br />请勿为了更新而先卸载或清除数据。</p></div></section>

        <section className="faq section-width" aria-labelledby="faq-title"><div><p className="section-kicker">还有一点小问题</p><h2 id="faq-title">出发前，<br />你可能想知道。</h2></div><div className="faq-list">{[
          ['需要学校账号吗？', '可以先匿名体验校园问答。查看个人课表、成绩、培养方案等学业信息时，需要使用本人学校账号完成验证。'],
          ['iPhone 可以用吗？', '目前提供 Android 客户端，需要 Android 9 或更高版本。暂未提供 iOS 客户端。'],
          ['学校连接过期了怎么办？', '先确认网络，再按 App 提示重试连接或完成学校验证。尚未过期的本机缓存仍可查看，学校要求的短信或验证码需要本人完成。'],
          ['小蛙是学校官方产品吗？', '小蛙助手是独立校园项目，不代表学校官方。校园服务的办理规则与最新信息，以相应服务方的说明为准。'],
        ].map(([question, answer]) => <details key={question}><summary>{question}<CaretDown size={20} /></summary><p>{answer}</p></details>)}</div></section>

        <footer className="site-footer section-width">
          <div><a href="#top" className="wordmark">小蛙助手</a><p>让校园日常，轻松一点。</p></div>
          <div className="footer-links"><button onClick={openGuide}>使用指南</button><button onClick={showPrivacy}>隐私说明</button>{support.publicContact && <a href={`mailto:${support.publicContact}`}>{support.publicContact}</a>}<a href="#top">回到顶部 <ArrowUpRight size={16} /></a></div>
          <p className="credits">小蛙助手项目组 · 独立校园项目，非学校官方服务。<br />角色素材：<a href="https://github.com/yugh6/Naiwa" target="_blank" rel="noreferrer">yugh6 / Naiwa</a> · 字体：小米 MiSans</p>
          <div className="filing-links">
            {filing.labels.map((label) => <a key={label} href={filing.url} target="_blank" rel="noopener noreferrer">{label}</a>)}
          </div>
        </footer>
      </div>
    </main>
    {modal && <Modal value={modal} close={() => setModal(null)} />}
  </>;
}

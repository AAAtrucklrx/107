import { useEffect, useRef, useState } from 'react';
import { ArrowDown, ArrowUpRight, CaretDown, CaretLeft, CaretRight, DownloadSimple, MagnifyingGlassPlus, List, X, BookOpen } from '@phosphor-icons/react';
import filing from '../content/filing.json';
import support from '../content/support.json';
import { DownloadPanel } from './DownloadPanel.jsx';
import { ComparisonSection } from './ComparisonSection.jsx';
import { FeatureBento } from './FeatureBento.jsx';
import { CompanionSection } from './CompanionSection.jsx';
import { ScreenshotGallery } from './ScreenshotGallery.jsx';
import { KnowledgeSection } from './KnowledgeSection.jsx';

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

function ScreenshotImage({ item }) {
  const [failed, setFailed] = useState(false);
  if (failed) return (
    <div role="status" className="image-error">
      <p>演示图未能加载。</p>
      <button className="text-button" onClick={() => setFailed(false)}>重新加载</button>
    </div>
  );
  return <img src={`/assets/${item.image}`} alt={item.alt} onError={() => setFailed(true)} />;
}

function Modal({ value, close }) {
  const ref = useRef(null);
  useEffect(() => {
    const dialog = ref.current;
    const focused = document.activeElement;
    dialog.showModal();
    const oldOverflow = document.body.style.overflow;
    document.body.style.overflow = 'hidden';
    return () => {
      dialog.close();
      document.body.style.overflow = oldOverflow;
      if (focused instanceof HTMLElement && focused.isConnected) focused.focus({ preventScroll: true });
    };
  }, []);
  const [imageIndex, setImageIndex] = useState(() => value.items?.indexOf(value.item) ?? 0);
  const item = value.items?.[imageIndex];
  const bodyRef = useRef(null);
  const canBrowse = value.items?.length > 1;
  const step = (direction) => {
    setImageIndex((current) => (current + direction + value.items.length) % value.items.length);
    bodyRef.current?.scrollTo(0, 0);
  };

  function handleKey(event) {
    if (event.key === 'Tab') {
      const targets = ref.current.querySelectorAll('button:not(:disabled), a[href], [tabindex="0"]');
      const first = targets[0];
      const last = targets[targets.length - 1];
      if (event.shiftKey && document.activeElement === first) {
        event.preventDefault();
        last.focus();
      } else if (!event.shiftKey && document.activeElement === last) {
        event.preventDefault();
        first.focus();
      }
    }
    if (canBrowse && (event.key === 'ArrowLeft' || event.key === 'ArrowRight')) {
      event.preventDefault();
      step(event.key === 'ArrowLeft' ? -1 : 1);
    }
  }

  return (
    <dialog ref={ref} className={`modal ${item ? 'image-modal' : ''}`}
      aria-labelledby="dialog-title"
      onCancel={(event) => { event.preventDefault(); close(); }}
      onClick={(event) => { if (event.target === ref.current) close(); }}
      onKeyDown={handleKey}>
      <div className="modal-head">
        <h2 id="dialog-title" aria-live="polite">{item?.title ?? value.title}</h2>
        <button className="icon-button" onClick={close} aria-label="关闭弹窗" autoFocus><X size={22} /></button>
      </div>
      <div ref={bodyRef} className="modal-body" tabIndex={0} role="region" aria-labelledby="dialog-title">
        {item ? <>
          <p className="image-disclosure">App 界面演示 · 数据为虚拟示例</p>
          <ScreenshotImage key={item.id} item={item} />
          <p className="image-description">{item.description}</p>
        </> : value.content}
      </div>
      {canBrowse && <div className="modal-pager">
        <button type="button" onClick={() => step(-1)}><CaretLeft />上一张</button>
        <span aria-live="polite">{imageIndex + 1} / {value.items.length}</span>
        <button type="button" onClick={() => step(1)}>下一张<CaretRight /></button>
      </div>}
    </dialog>
  );
}

export function App() {
  const [menu, setMenu] = useState(false);
  const [modal, setModal] = useState(null);
  const menuRef = useRef(null);
  const menuButtonRef = useRef(null);
  const openImage = (item, items = [item]) => setModal({ item, items });

  useEffect(() => {
    if (!menu) return;
    const handleKey = (event) => { if (event.key === 'Escape') { setMenu(false); menuButtonRef.current?.focus(); } };
    const outside = (event) => { if (!menuRef.current?.contains(event.target) && !menuButtonRef.current?.contains(event.target)) setMenu(false); };
    document.addEventListener('keydown', handleKey); document.addEventListener('pointerdown', outside);
    return () => { document.removeEventListener('keydown', handleKey); document.removeEventListener('pointerdown', outside); };
  }, [menu]);
  const openGuide = async () => {
    if (menu) menuButtonRef.current?.focus();
    setMenu(false);
    const { default: guide } = await import('../content/guide.md?raw');
    setModal({ title: '使用指南', content: <RichText text={guide} /> });
  };
  const openChangelog = async () => {
    const { default: changelog } = await import('../content/changelog.md?raw');
    setModal({ title: '更新说明', content: <RichText text={changelog} /> });
  };
  const showPrivacy = async () => {
    const { default: privacy } = await import('../content/privacy-summary.json');
    setModal({ title: '隐私说明', content: <div className="document-prose"><p>{privacy.intro}</p><p className="document-notice">{privacy.notice}</p>{privacy.sections.map((section) => <section key={section.id}><h3>{section.title}</h3><p>{section.body}</p>{section.links?.map((link) => <p key={link.url}><a href={link.url} target="_blank" rel="noreferrer">{link.label}</a></p>)}</section>)}{privacy.formalPolicyUrl && <p><a href={privacy.formalPolicyUrl}>打开完整隐私说明页面</a></p>}</div> });
  };
  return <>
    <a className="skip-link" href="#comparison">跳到场景对比</a>
    <main id="top">
      <section className="hero" aria-labelledby="hero-title">
        <picture className="hero-scene"><source media="(max-width: 600px)" srcSet="/assets/campus-640.webp 640w, /assets/campus-960.webp 960w" sizes="100vw" /><img src="/assets/campus-1600.webp" width="1600" height="1200" alt="校园晴空下，奶蛙伙伴们围在 I 爱科大的立体字前合影" fetchPriority="high" /></picture>
        <header className="site-header">
          <a className="wordmark" href="#top" aria-label="小蛙助手首页">小蛙助手</a>
          <nav className="desktop-nav" aria-label="主导航"><a href="#comparison">场景对比</a><a href="#knowledge">知识库</a><a href="#screenshots">界面图集</a><button onClick={openGuide}>使用指南</button><a className="button button-small" href="#download">下载 Android APK <ArrowUpRight size={18} /></a></nav>
          <button ref={menuButtonRef} className="icon-button menu-toggle" aria-label={menu ? '关闭菜单' : '打开菜单'} aria-expanded={menu} aria-controls="mobile-menu" onClick={() => setMenu(!menu)}>{menu ? <X size={26} /> : <List size={26} />}</button>
          {menu && <nav ref={menuRef} id="mobile-menu" className="mobile-menu glass" aria-label="手机导航"><a href="#comparison" onClick={() => setMenu(false)}>场景对比<ArrowDown size={18} /></a><a href="#knowledge" onClick={() => setMenu(false)}>校园知识库<BookOpen size={18} /></a><a href="#screenshots" onClick={() => setMenu(false)}>界面图集<MagnifyingGlassPlus size={18} /></a><button onClick={openGuide}>使用指南<BookOpen size={18} /></button><a href="#download" onClick={() => setMenu(false)}>下载 Android APK<DownloadSimple size={18} /></a></nav>}
        </header>
        <div className="hero-heading"><p>科大人的随身校园助手。</p><h1 id="hero-title"><span>小蛙</span><span>助手</span></h1></div>
        <div className="hero-dock glass"><span className="dock-summary">直连教务与评课社区 · 通用 AI 查不到的科大信息</span><span className="dock-divider" aria-hidden="true" /><a className="button" href="#download">下载 Android APK <ArrowDown size={22} /></a><a className="explore" href="#comparison">向下探索 <CaretDown size={18} /></a></div>
      </section>

      <div className="scenic-content">
        <div className="scenic-backdrop" aria-hidden="true" />
        <ComparisonSection onOpen={openImage} />
        <FeatureBento onOpen={openImage} />
        <KnowledgeSection />
        <ScreenshotGallery onOpen={openImage} />
        <CompanionSection onExplain={setModal} />

        <DownloadPanel onGuide={openGuide} onPrivacy={showPrivacy} onModal={setModal}
          onChangelog={openChangelog} />

        <section className="faq section-width surface" aria-labelledby="faq-title"><div><h2 className="section-title" id="faq-title">常见问题</h2></div><div className="faq-list">{[
          ['不用登录学校账号也能用吗？', '可以。匿名模式直接开放校园问答，能查食堂、图书馆、校车、评课、导师实验室与官方通知；查个人课表、成绩、培养方案和五育进度时再登录本人学校账号。'],
          ['除了查课表，还能问哪些校园信息？', '内置 75 篇精编校园指南、权威校园库（2,563 名师资、82 个实验室、84 个院系单位、131 条官方通知、27 份政策）以及每月更新的评课库，需要最新动态时还会自动联网核实，并附上可展开的出处卡片。'],
          ['怎么更新到最新版本？', '1.3.17 及以上版本打开 App 会自动提示更新，也可以在「我的 → 版本与更新」一键下载并校验安装；更早版本直接从本页下载 APK 覆盖安装即可，不用卸载旧版。'],
          ['iPhone 可以用吗？', '目前提供 Android 客户端（需 Android 9 及以上），暂未提供 iOS 客户端。'],
          ['学校连接过期了怎么办？', 'App 会优先在后台自动复用学校会话；如遇学校要求短信或验证码，按提示点「学校验证」完成即可。未过期的本机课表和成绩缓存仍可照常查看。'],
          ['小蛙是学校官方产品吗？', '小蛙助手是独立校园项目，不代表学校官方。具体政策与办理要求以学校最新通知为准，学校密码如选择本机自动填充也仅加密保存在你自己的手机里，不上传服务器。'],
        ].map(([question, answer]) => <details key={question}><summary>{question}<CaretDown size={20} /></summary><p>{answer}</p></details>)}</div></section>

        <footer className="site-footer section-width surface">
          <div><a href="#top" className="wordmark">小蛙助手</a><p>科大人的随身校园助手。</p></div>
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

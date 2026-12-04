import { AndroidLogo, CalendarDots, ChatsCircle, MagnifyingGlassPlus, MapTrifold, ShieldCheck } from '@phosphor-icons/react';
import screenshots from '../content/screenshots.json';
import './bento.css';

const capabilities = [
  {
    id: 'chat', icon: ChatsCircle, title: '问一句，直接整理成卡片给你',
    detail: '问答分色好读，每条带校内出处和直达链接，回答太长还能接着写完。',
    preview: 'chat-rich-bubbles',
  },
  {
    id: 'academic', icon: CalendarDots, title: '课表、成绩与培养方案',
    detail: '周课表、日课表、4.3 制 GPA 和培养方案进度全在这，断网也能打开看。',
    preview: 'academic-program',
  },
  {
    id: 'activities', icon: MapTrifold, title: '五育学时与校园服务',
    detail: '查青春科大五育进度、找近期可报活动，常用校内办事入口也能一键直达。',
    preview: 'activities-overview',
  },
  {
    id: 'privacy', icon: ShieldCheck, title: '不登录也能问，密码只留本机',
    detail: '不登录就能查评课、导师和校园指南；登录密码只加密存在你自己手机里，随时可一键清空。',
    preview: 'chat-sources',
  },
  {
    id: 'android', icon: AndroidLogo, title: '打开就能自动升级',
    detail: '有新版自动提醒，在 App 里直接下载覆盖安装，不用卸载，旧数据全留着。',
    preview: 'pet-settings',
  },
];

export function FeatureBento({ onOpen }) {
  return (
    <section id="features" className="capabilities surface section-width" aria-labelledby="capabilities-title">
      <header className="section-header">
        <h2 id="capabilities-title" className="section-title">小蛙能帮你做什么？</h2>
        <p className="capabilities-hint">点任意截图可放大看细节（界面内个人数据为虚拟示例）</p>
      </header>
      <div className="capability-grid">
        {capabilities.map(({ id, icon: Icon, title, detail, preview }) => {
          const item = screenshots.items.find((shot) => shot.id === preview);
          return (
            <article key={id} className={`capability surface capability-${id}`}>
              <div className="capability-copy">
                <span className="capability-icon"><Icon size={24} weight="duotone" aria-hidden="true" /></span>
                <h3>{title}</h3>
                <p>{detail}</p>
              </div>
              <button className="capability-preview" type="button" onClick={() => onOpen(item)} aria-label={`放大界面演示：${item.title}`}>
                <img src={`/assets/${item.image}`} alt={item.alt} loading="lazy" width="391" height="844" />
                <span className="capability-zoom"><MagnifyingGlassPlus size={18} aria-hidden="true" /></span>
              </button>
            </article>
          );
        })}
      </div>
    </section>
  );
}

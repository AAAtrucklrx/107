import { useRef, useState } from 'react';
import {
  ArrowUpRight, Books, CalendarDots, Database, Flask, LinkSimple,
  MagnifyingGlassPlus, Quotes, ShieldCheck, Student, Trophy,
} from '@phosphor-icons/react';
import screenshots from '../content/screenshots.json';
import './comparison.css';

const scenarios = [
  {
    id: 'reviews', label: '选课评课', icon: Books, preview: 'chat-rich-bubbles',
    question: '数据结构，马建辉、龚伟合教的班怎么样？',
    general: '只搜课名，常把不同老师的班混在一起；哪一届写的、原帖在哪，根本没法核对。',
    answer: <>直接从 <strong>5,765 门课、45,183 条真实评课</strong>里定位到合教班：<strong>9.5 分、10 条评价</strong>，连“实验做过哈夫曼压缩、选做加分”都清清楚楚，还能点原帖核对。</>,
    source: { label: '查看合教班评课原帖', url: 'https://icourse.club/course/20657' },
  },
  {
    id: 'schedule', label: '课表与空教室', icon: CalendarDots, preview: 'academic-overview',
    question: '明天早上有课吗？顺便找间三教空教室。',
    general: '顶多查到公开作息表，看不到你自己的课表，更不知道三教现在哪间教室空着。',
    answer: <>登录后直接读取<strong>本人周课表、日课表</strong>，同时查三教实时空教室；时间、节次和地点直接排成表格，断网也能看本机缓存课表。</>,
  },
  {
    id: 'faculty', label: '导师与实验室', icon: Flask, preview: 'chat-faculty',
    question: '推荐几位做 NLP 或语音方向的导师和实验室。',
    general: '泛搜经常把同名导师搞混，动不动漏掉国家级实验室，还容易给一堆打不开的死链。',
    answer: <>直接检索校内 <strong>2,563 位师资和 82 个实验室</strong>，按方向列出相关导师，也能找到<strong>语音及语言信息处理国家工程研究中心</strong>，每条都附官网出处。</>,
    source: { label: '查看工程研究中心官网', url: 'https://nelslip.ustc.edu.cn/' },
  },
  {
    id: 'activities', label: '五育与成绩', icon: Trophy, preview: 'activities-overview',
    question: '我离毕业还差多少二课学时？这学期 GPA 怎么算？',
    general: '只能讲通用的学时和绩点规则，进不去青春科大，也看不到你的教务成绩单。',
    answer: <>连接<strong>青春科大与本人成绩单</strong>，直接看五育学时分布、挑近期可报活动，再按科大 <strong>4.3 制</strong>统计本学期绩点。</>,
  },
];

const proofPoints = [
  { icon: Database, title: '45,183 条真实评课', detail: '每月自动更新' },
  { icon: Student, title: '2,563 位师资', detail: '82 个实验室 · 84 个院系单位' },
  { icon: LinkSimple, title: '直连教务与青春科大', detail: '查课表、成绩、二课直接出表格' },
  { icon: ShieldCheck, title: '密码仅留本机', detail: '只加密存在你的手机里，不上传服务器' },
];

export function ComparisonSection({ onOpen }) {
  const [selected, setSelected] = useState(0);
  const tabs = useRef([]);
  const scene = scenarios[selected];
  const preview = screenshots.items.find((item) => item.id === scene.preview);

  function handleTabKey(event, index) {
    let next;
    switch (event.key) {
      case 'ArrowRight': next = (index + 1) % scenarios.length; break;
      case 'ArrowLeft': next = (index + scenarios.length - 1) % scenarios.length; break;
      case 'ArrowDown':
      case 'ArrowUp': {
        if (!window.matchMedia('(max-width: 540px)').matches) return;
        next = (index + 2) % scenarios.length;
        break;
      }
      case 'Home': next = 0; break;
      case 'End': next = scenarios.length - 1; break;
      default: return;
    }
    event.preventDefault();
    setSelected(next);
    tabs.current[next].focus();
  }

  return (
    <section id="comparison" className="comparison section-width" aria-labelledby="comparison-title">
      <div className="comparison-main">
        <div className="comparison-content">
          <div className="comparison-heading">
            <h2 id="comparison-title">为什么不是普通 AI？</h2>
            <p>通用 AI 只能靠猜和泛搜，小蛙直接连上科大的教务、评课社区和校内资料库。</p>
          </div>
          <div className="comparison-tabs" role="tablist" aria-label="选择科大场景">
            {scenarios.map(({ id, label, icon: Icon }, index) => (
              <button key={id} id={`compare-tab-${id}`} ref={(node) => { tabs.current[index] = node; }}
                type="button" role="tab" aria-selected={selected === index}
                aria-controls="compare-panel" tabIndex={selected === index ? 0 : -1}
                onClick={() => setSelected(index)} onKeyDown={(event) => handleTabKey(event, index)}>
                <Icon size={18} aria-hidden="true" />{label}
              </button>
            ))}
          </div>
          <div id="compare-panel" role="tabpanel" aria-labelledby={`compare-tab-${scene.id}`} tabIndex={0} className="compare-panel">
            <div className="compare-question"><Quotes weight="fill" size={30} aria-hidden="true" /><h3>{scene.question}</h3></div>
            <dl className="compare-answers">
              <div className="compare-general"><dt>一般 AI</dt><dd>{scene.general}</dd></div>
              <div className="compare-xiaowa">
                <dt>小蛙助手</dt>
                <dd>{scene.answer}
                  {scene.source && <a className="compare-source" href={scene.source.url} target="_blank" rel="noopener noreferrer">{scene.source.label}<ArrowUpRight size={15} aria-hidden="true" /></a>}
                </dd>
              </div>
            </dl>
          </div>
        </div>
        <button id="compare-preview" className="compare-preview" type="button" onClick={() => onOpen(preview)} aria-label={`放大${scene.label}界面演示：${preview.title}`}>
          <span className="compare-screen"><img src={`/assets/${preview.image}`} alt={preview.alt} width="391" height="844" loading="lazy" /></span>
          <span className="compare-preview-caption"><span><strong>{preview.title}</strong><small>App 界面演示 · 数据为虚拟示例</small></span><MagnifyingGlassPlus size={22} aria-hidden="true" /></span>
        </button>
      </div>
      <ul className="comparison-proofs">
        {proofPoints.map(({ icon: Icon, title, detail }) => <li key={title}><Icon size={20} weight="duotone" aria-hidden="true" /><div><strong>{title}</strong><small>{detail}</small></div></li>)}
      </ul>
    </section>
  );
}

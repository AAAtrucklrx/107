import { useState } from 'react';
import { ArrowUpRight, ArrowsHorizontal, GraduationCap, HandTap, SpeakerSlash } from '@phosphor-icons/react';
import './companion.css';

const lines = {
  poke: ['别戳了，作业写完了吗', 'GPA多少啊这么闲', '闲的，有这功夫不如去也西湖看黑天鹅'],
  grade: ['少废话你GPA多少', '别抖，先看看有没有被两面包夹芝士', '4.3dl 还是 3.3 选手，开奖了'],
  peek: ['先靠边，不挡你', '有事叫我'],
};

const actions = [
  { id: 'poke', label: '戳一下', Icon: HandTap },
  { id: 'grade', label: '查成绩彩蛋', Icon: GraduationCap },
  { id: 'peek', label: '贴边探头演示', Icon: ArrowsHorizontal },
];

function CompanionGuide() {
  return <div className="document-prose">
    <p>打开 App 顶栏的「奶蛙」就能互动；进「我的 → 奶蛙桌宠」，可以换造型、开原声、开减少动画，或者随时收起再叫出来。</p>
    <ul>
      <li><strong>贴边不挡屏：</strong>把奶蛙拖到屏幕左边或右边，它会半身探头靠边站，轻点一下就能弹回来。</li>
      <li><strong>5 套造型随便换：</strong>经典原版、学霸、程序员、摸鱼、世界名画任选一套常驻；查资料、熬夜或干饭时还会自己临时变装。</li>
      <li><strong>隐藏彩蛋：</strong>快速连戳五下能把奶蛋戳出来，查空教室还有机会碰见奶鼠；打开「成绩页互动」，看成绩时奶蛙也会冷不丁吐槽一句。</li>
      <li><strong>17 段奶蛙原声：</strong>1.3.20 给每个动作都配了真实奶蛙原声；默认静音，在自习室打开也不会突然出声。</li>
    </ul>
  </div>;
}

export function CompanionSection({ onExplain }) {
  const [reaction, setReaction] = useState({ line: '有事叫我', action: '', turn: 0, side: 'left' });

  function play(action) {
    const options = lines[action].filter(line => line !== reaction.line);
    const switchSide = action === 'peek';
    setReaction({
      action,
      line: options[Math.floor(Math.random() * options.length)],
      turn: reaction.turn + 1,
      side: switchSide ? (reaction.side === 'right' ? 'left' : 'right') : reaction.side,
    });
  }

  return <section id="companion" className="naiwa-play section-width surface" aria-labelledby="companion-title">
    <div className="naiwa-stage">
      <div className="naiwa-bubble" role="status" aria-label="奶蛙说" aria-atomic="true">{reaction.line}</div>
      <div key={reaction.turn} className="naiwa-actor" data-action={reaction.action} data-side={reaction.side}>
        <img src="/assets/naiwa-idle.png" alt="抱着肚子的黄色奶蛙" width="288" height="368" loading="lazy" />
      </div>
    </div>
    <div className="naiwa-copy">
      <div className="naiwa-heading"><h2 className="section-title" id="companion-title">和奶蛙玩一会儿</h2><span>1.3.20</span></div>
      <p>拖到屏幕边上会乖乖探头不挡字；5 套造型随时切，查资料、干饭、熬夜还会自己变装。连戳五下能把奶蛋戳出来，查空教室还有机会碰见奶鼠。</p>
      <p className="naiwa-sound"><SpeakerSlash size={18} aria-hidden="true" />17 段真实奶蛙原声，默认静音，在自习室打开也不会突然出声。</p>
      <div className="naiwa-actions">
        {actions.map(({ id, label, Icon }) => <button type="button" key={id} onClick={() => play(id)}>
          <Icon size={19} aria-hidden="true" />{label}
        </button>)}
      </div>
      <button className="naiwa-guide" type="button" onClick={() => onExplain({ title: 'App 里的奶蛙玩法', content: <CompanionGuide /> })}>
        看看 App 里怎么玩 <ArrowUpRight size={16} aria-hidden="true" />
      </button>
    </div>
  </section>;
}

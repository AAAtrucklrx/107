import { useEffect, useRef, useState } from 'react';
import {
  AddressBook, Books, Briefcase, CaretDown, ChatCenteredText, Check, Copy,
  Flask, ForkKnife, IdentificationCard, Megaphone, Student, Trophy,
} from '@phosphor-icons/react';
import knowledge from '../content/knowledge.json';
import './knowledge.css';

const categories = [...knowledge.categories, ...knowledge.collections];
const icons = {
  academic: Student,
  'campus-life': ForkKnife,
  'campus-affairs': IdentificationCard,
  'second-classroom': Trophy,
  research: Flask,
  graduation: Briefcase,
  contacts: AddressBook,
  reviews: ChatCenteredText,
  'official-notices': Megaphone,
};

async function copyQuestion(text) {
  if (navigator.clipboard?.writeText) {
    await navigator.clipboard.writeText(text);
    return;
  }

  const previousFocus = document.activeElement;
  const input = document.createElement('textarea');
  input.value = text;
  input.readOnly = true;
  input.setAttribute('aria-label', '待复制的示例问题');
  input.style.cssText = 'position:fixed;inset:0 auto auto 0;width:1px;height:1px;opacity:0;pointer-events:none;';
  document.body.append(input);
  try {
    input.select();
    input.setSelectionRange(0, text.length);
    if (!document.execCommand('copy')) throw new Error('Copy unavailable');
  } finally {
    input.remove();
    if (previousFocus instanceof HTMLElement && previousFocus.isConnected) {
      previousFocus.focus({ preventScroll: true });
    }
  }
}

export function KnowledgeSection() {
  const [feedback, setFeedback] = useState(null);
  const copyAttempt = useRef(0);

  useEffect(() => () => { copyAttempt.current += 1; }, []);

  async function handleCopy(category) {
    const attempt = ++copyAttempt.current;
    setFeedback({ id: category.id, state: 'pending', message: '正在复制…' });
    try {
      await copyQuestion(category.example);
      if (attempt === copyAttempt.current) {
        setFeedback({ id: category.id, state: 'success', message: '已复制，打开 App 试着问' });
      }
    } catch {
      if (attempt === copyAttempt.current) {
        setFeedback({ id: category.id, state: 'error', message: '未能复制，请选择或长按问题文字手动复制。' });
      }
    }
  }

  return (
    <section id="knowledge" className="knowledge-section section-width surface" aria-labelledby="knowledge-title">
      <header className="section-header knowledge-heading">
        <div>
          <h2 className="section-title" id="knowledge-title">校园知识库</h2>
          <p>{knowledge.interactionHint}</p>
        </div>
        <span className="knowledge-coverage"><Books size={19} aria-hidden="true" />
          {knowledge.documentCount} 篇指南 · {categories.length} 类主题
        </span>
      </header>

      <ul className="knowledge-categories">
        {categories.map((category) => {
          const current = feedback?.id === category.id ? feedback : null;
          const feedbackId = `knowledge-copy-${category.id}`;
          const Icon = icons[category.id] ?? Books;
          return (
            <li key={category.id} className="knowledge-category">
              <details>
                <summary>
                  <span className="knowledge-icon"><Icon size={21} aria-hidden="true" /></span>
                  <span className="knowledge-category-name">{category.name}</span>
                  <small>{category.coverage ?? `${category.documentCount} 篇`}</small>
                  <CaretDown className="knowledge-caret" size={15} weight="bold" aria-hidden="true" />
                </summary>
                <div className="knowledge-detail">
                  <p>{category.topics.join('、')}。</p>
                  <button type="button" className="knowledge-example" onClick={() => handleCopy(category)}
                    aria-label={`复制示例问题：${category.example}`}
                    aria-describedby={feedbackId} aria-busy={current?.state === 'pending'}>
                    <span>{category.example}</span>
                    {current?.state === 'success'
                      ? <Check size={17} aria-hidden="true" />
                      : <Copy size={17} aria-hidden="true" />}
                  </button>
                  <p id={feedbackId} className="knowledge-copy-feedback" role="status">{current?.message}</p>
                </div>
              </details>
            </li>
          );
        })}
      </ul>

      <details className="knowledge-sources">
        <summary>资料来源与核对时间 <CaretDown size={15} aria-hidden="true" /></summary>
        <p>{knowledge.authoritySummary}</p>
        <p>{knowledge.personalDataNote}</p>
        <p>{knowledge.checkedLabel}。{knowledge.freshnessNote}</p>
      </details>
    </section>
  );
}

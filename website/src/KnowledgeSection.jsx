import { useEffect, useRef, useState } from 'react';
import { CaretDown, Check, Copy } from '@phosphor-icons/react';
import knowledge from '../content/knowledge.json';
import './knowledge.css';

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
    <section id="knowledge" className="knowledge-section section-width" aria-labelledby="knowledge-title">
      <div className="knowledge-heading">
        <h2 id="knowledge-title">{knowledge.title}</h2>
        <p>{knowledge.description}</p>
      </div>

      <div className="knowledge-panel glass">
        <div className="knowledge-overview">
          <p>已整理 <strong>{knowledge.documentCount} 篇资料</strong>，覆盖 {knowledge.categories.length} 类校园主题。</p>
          <p className="knowledge-hint">{knowledge.interactionHint}</p>
        </div>

        <ul className="knowledge-categories">
          {knowledge.categories.map((category) => {
            const current = feedback?.id === category.id ? feedback : null;
            const feedbackId = `knowledge-copy-${category.id}`;
            return (
              <li className="knowledge-category" key={category.id}>
                <details>
                  <summary>
                    <h3>{category.name}<span>{category.documentCount} 篇</span></h3>
                    <CaretDown className="knowledge-caret" size={18} aria-hidden="true" />
                  </summary>
                  <p className="knowledge-topics">{category.topics.join('、')}。</p>
                </details>
                <button
                  type="button"
                  className="knowledge-example"
                  onClick={() => handleCopy(category)}
                  aria-label={`复制示例问题：${category.example}`}
                  aria-describedby={feedbackId}
                  aria-busy={current?.state === 'pending'}
                >
                  <span>{category.example}</span>
                  {current?.state === 'success'
                    ? <Check size={18} aria-hidden="true" />
                    : <Copy size={18} aria-hidden="true" />}
                </button>
                <p id={feedbackId} className="knowledge-copy-feedback" role="status" aria-live="polite" aria-atomic="true">
                  {current?.message ?? ''}
                </p>
              </li>
            );
          })}
        </ul>

        <div className="knowledge-notes">
          <p className="knowledge-personal-note">{knowledge.personalDataNote}</p>
          <p className="knowledge-audit-note"><span>{knowledge.checkedLabel}。</span><span>{knowledge.freshnessNote}</span></p>
        </div>
      </div>
    </section>
  );
}

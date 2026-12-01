import { useEffect, useId, useRef, useState } from 'react';
import { CaretLeft, CaretRight } from '@phosphor-icons/react';
import screenshots from '../content/screenshots.json';
import './gallery.css';

function ScreenshotImage({ item }) {
  const [failed, setFailed] = useState(false);
  useEffect(() => setFailed(false), [item.image]);
  if (failed) return <span className="screenshot-gallery__image-error" role="status">图片暂时未能加载<span>点击查看大图</span></span>;
  const source = item.image.startsWith('/') ? item.image : `/assets/${item.image}`;
  return <img src={source} alt={item.alt} width="780" height="1597" loading="lazy" decoding="async" onError={() => setFailed(true)} />;
}

function ScreenshotRow({ category, items, onOpen }) {
  const trackRef = useRef(null);
  const [edges, setEdges] = useState({ start: true, end: true });
  const instanceId = useId();
  const headingId = `screenshot-category-${instanceId}`;
  const trackId = `screenshot-track-${instanceId}`;

  useEffect(() => {
    const track = trackRef.current;
    const updateEdges = () => {
      const start = track.scrollLeft <= 2;
      const end = track.scrollLeft + track.clientWidth >= track.scrollWidth - 2;
      setEdges((previous) => previous.start === start && previous.end === end ? previous : { start, end });
    };
    updateEdges();
    track.addEventListener('scroll', updateEdges, { passive: true });
    const observer = new ResizeObserver(updateEdges);
    observer.observe(track);
    return () => {
      track.removeEventListener('scroll', updateEdges);
      observer.disconnect();
    };
  }, []);

  const move = (direction) => {
    const track = trackRef.current;
    const card = track.firstElementChild;
    const step = card.getBoundingClientRect().width + parseFloat(getComputedStyle(track).columnGap);
    const left = direction === 'start' ? 0 : direction === 'end' ? track.scrollWidth : track.scrollLeft + direction * step;
    track.scrollTo({ left, behavior: window.matchMedia('(prefers-reduced-motion: reduce)').matches ? 'instant' : 'smooth' });
  };

  const onKeyDown = (event) => {
    if (event.target !== event.currentTarget) return;
    const directions = { ArrowLeft: -1, ArrowRight: 1, Home: 'start', End: 'end' };
    if (!(event.key in directions)) return;
    event.preventDefault();
    move(directions[event.key]);
  };

  return <div className="screenshot-gallery__category">
    <div className="screenshot-gallery__row-heading">
      <h3 id={headingId}>{category}<span>{items.length} 张</span></h3>
      <div className="screenshot-gallery__controls" role="group" aria-label={`${category}截图翻页`}>
        <button type="button" onClick={() => move(-1)} disabled={edges.start} aria-controls={trackId} aria-label={`上一张${category}截图`}><CaretLeft size={19} weight="bold" /></button>
        <button type="button" onClick={() => move(1)} disabled={edges.end} aria-controls={trackId} aria-label={`下一张${category}截图`}><CaretRight size={19} weight="bold" /></button>
      </div>
    </div>
    <div id={trackId} ref={trackRef} className="screenshot-gallery__track" role="region" aria-labelledby={headingId} tabIndex={0} onKeyDown={onKeyDown}>
      {items.map((item) => <figure key={item.id} className="screenshot-gallery__item">
        <button type="button" className="screenshot-gallery__preview" onClick={() => onOpen(item)} aria-label={`查看${item.title}完整界面`}>
          <ScreenshotImage item={item} />
          <span className="screenshot-gallery__zoom" aria-hidden="true">放大查看</span>
        </button>
        <figcaption className="screenshot-gallery__caption">
          <h4>{item.title}</h4>
          {item.description && <p>{item.description}</p>}
        </figcaption>
      </figure>)}
    </div>
  </div>;
}

export function ScreenshotGallery({ onOpen }) {
  const headingId = `screenshot-gallery-heading-${useId()}`;
  const items = screenshots.items ?? [];
  const categories = [...new Set(items.map((item) => item.category))];

  return <section id="screenshots" className="screenshot-gallery section-width" aria-labelledby={headingId}>
    <div className="screenshot-gallery__heading">
      <div>
        <p className="screenshot-gallery__label">App界面演示 · 数据为虚拟示例</p>
        <h2 id={headingId}>把校园日常，<br />展开看看。</h2>
      </div>
      <p className="screenshot-gallery__intro">同类左右滑动，向下发现更多。<br />{items.length} 张界面演示，点开就能放大。</p>
    </div>
    <div className="screenshot-gallery__rows">
      {categories.map((category) => <ScreenshotRow key={category} category={category} items={items.filter((item) => item.category === category)} onOpen={onOpen} />)}
    </div>
  </section>;
}

export default ScreenshotGallery;

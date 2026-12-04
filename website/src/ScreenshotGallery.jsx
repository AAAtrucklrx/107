import { useId, useState } from 'react';
import { CaretDown, MagnifyingGlassPlus } from '@phosphor-icons/react';
import screenshots from '../content/screenshots.json';
import './gallery.css';

const previewLimit = 6;
const items = screenshots.items;
const categories = [...new Set(items.map((item) => item.category))];
const categoryCovers = categories.map((category) => items.find((item) => item.category === category));
const overview = [...categoryCovers, ...items.filter((item) => !categoryCovers.includes(item))];

function GalleryPreview({ item, onOpen }) {
  const [failed, setFailed] = useState(false);

  return (
    <button
      type="button"
      className="gallery-preview"
      aria-label={`查看${item.title}完整界面`}
      onClick={() => onOpen(item)}
    >
      <span className="gallery-thumbnail" data-preview={item.id}>
        {failed ? <span className="gallery-image-error">图片暂时未能加载</span> : (
          <img src={`/assets/${item.image}`} alt={item.alt} width="780" height="1597"
            loading="lazy" decoding="async" onError={() => setFailed(true)} />
        )}
        <span className="gallery-zoom"><MagnifyingGlassPlus size={16} aria-hidden="true" /></span>
      </span>
      <span className="gallery-caption">
        <span>{item.category}</span>
        <strong>{item.title}</strong>
      </span>
    </button>
  );
}

export function ScreenshotGallery({ onOpen }) {
  const filterId = useId();
  const [selected, setSelected] = useState('全部');
  const [expanded, setExpanded] = useState(false);
  const matching = selected === '全部' ? overview : items.filter((item) => item.category === selected);
  const visible = expanded ? matching : matching.slice(0, previewLimit);

  return (
    <section id="screenshots" className="screenshot-gallery section-width surface" aria-labelledby="screenshots-title">
      <header className="section-header gallery-heading">
        <h2 className="section-title" id="screenshots-title">界面图集</h2>
        <p>App界面演示 · 数据为虚拟示例</p>
      </header>
      <fieldset className="gallery-filters">
        <legend>按功能筛选界面</legend>
        {['全部', ...categories].map((category) => (
          <label key={category} className="gallery-filter">
            <input type="radio" name={filterId} value={category} checked={selected === category}
              aria-controls="gallery-results"
              onChange={() => { setSelected(category); setExpanded(false); }} />
            <span>{category}</span>
          </label>
        ))}
      </fieldset>
      <ul className="gallery-grid" id="gallery-results">
        {visible.map((item) => (
          <li key={item.id}><GalleryPreview item={item} onOpen={(preview) => onOpen(preview, matching)} /></li>
        ))}
      </ul>
      <div className="gallery-footer">
        <p role="status">已展示 {visible.length} / {matching.length} 张</p>
        {matching.length > previewLimit && (
          <button type="button" className="gallery-disclosure" aria-controls="gallery-results"
            aria-expanded={expanded} onClick={() => setExpanded(!expanded)}>
            {expanded ? '收起' : `展开全部 ${matching.length} 张界面演示`}
            <CaretDown size={16} weight="bold" aria-hidden="true" />
          </button>
        )}
      </div>
    </section>
  );
}

export default ScreenshotGallery;

import { useEffect, useState } from 'react';
import { AndroidLogo, ArrowUpRight, BookOpen, CaretDown, Check, ClockCounterClockwise, Copy, DownloadSimple, ShieldCheck } from '@phosphor-icons/react';
import resources from '../content/resources.json';
import { resolveDownload } from './download.js';

const { apk, app } = resources;

export function DownloadPanel({ onGuide, onPrivacy, onChangelog, onModal }) {
  const [localStatus, setLocalStatus] = useState(undefined);
  const [copyState, setCopyState] = useState('');
  const [qr, setQr] = useState(null);
  const [retry, setRetry] = useState(0);
  const download = resolveDownload(resources, { dev: import.meta.env.DEV, hostname: window.location.hostname, localStatus });

  useEffect(() => {
    if (!import.meta.env.DEV || apk.publiclyApproved) return;
    const controller = new AbortController();
    fetch('/__local-downloads/status', { signal: controller.signal })
      .then((response) => response.ok ? response.json() : { available: false })
      .then(setLocalStatus)
      .catch((error) => { if (error.name !== 'AbortError') setLocalStatus({ available: false }); });
    return () => controller.abort();
  }, [retry]);

  useEffect(() => {
    let current = true;
    if (download.isPublic && download.available) {
      import('qrcode')
        .then(({ default: QRCode }) => QRCode.toDataURL(download.href, { margin: 4, width: 300, color: { dark: '#073b50', light: '#ffffff' } }))
        .then((result) => { if (current) setQr(result); })
        .catch(() => { if (current) setQr(null); });
    } else {
      setQr(null);
    }
    return () => { current = false; };
  }, [download.href, download.isPublic, download.available]);

  useEffect(() => {
    if (!copyState) return;
    const timer = setTimeout(() => setCopyState(''), 3000);
    return () => clearTimeout(timer);
  }, [copyState]);

  async function copyHash() {
    try {
      await navigator.clipboard.writeText(apk.sha256);
      setCopyState('校验值已复制');
    } catch {
      setCopyState('无法自动复制，请选中或长按校验值复制。');
    }
  }

  const documents = [
    { title: '使用指南', note: '安装、登录与日常用法', Icon: BookOpen, open: onGuide },
    { title: '更新说明', note: `查看 ${apk.version} 的新功能`, Icon: ClockCounterClockwise, open: onChangelog },
    { title: '隐私与数据', note: '密码、缓存与数据删除说明', Icon: ShieldCheck, open: onPrivacy },
  ];
  return (
    <section id="download" className="download-panel surface section-width" aria-labelledby="download-title">
      <div className="download-intro">
        <div className="download-heading">
          <span className="download-mark"><AndroidLogo weight="fill" size={29} /></span>
          <h2 className="section-title" id="download-title">下载小蛙助手</h2>
        </div>
        <div className="download-main">
          <div>
            <div className="release-meta">
              <strong>v{apk.version}</strong><span>{apk.sizeLabel}</span><span>{app.platformLabel}</span>
            </div>
            <p className="release-date">{apk.builtOn} · {download.isPublic ? '正式下载' : '本地候选版'}</p>
            <div className="download-action">
              {download.available
                ? <a className="button" href={download.href} download={apk.fileName}>{download.label}<DownloadSimple size={20} /></a>
                : <button className="button" disabled>{download.label}<DownloadSimple size={20} /></button>}
            </div>
            <p className="download-note" role="status">{download.note}</p>
            {import.meta.env.DEV && !download.available && localStatus && <button className="text-button"
              onClick={() => { setLocalStatus(undefined); setRetry((count) => count + 1); }}>重新检查下载文件</button>}
            {!download.isPublic && <p className="local-note">当前预览的安装包仅在本机可下载。正式地址确认后提供手机扫码下载。</p>}
          </div>
          {qr && <button type="button" className="qr-preview" aria-label="放大 APK 下载二维码"
            onClick={() => onModal({ title: '扫码下载小蛙助手', content: <div className="qr-dialog">
              <img src={qr} width="266" height="266" alt="手机扫描二维码下载同一版本 APK" />
              <p>v{apk.version} · {apk.sizeLabel} · {app.platformLabel}</p>
              <a className="button" href={download.href} download={apk.fileName}>{download.label}<DownloadSimple size={18} /></a>
            </div> })}>
            <img className="qr-code" src={qr} width="104" height="104" alt="手机扫描二维码下载同一版本 APK" />
            <span>放大二维码</span>
          </button>}
        </div>
        <details className="checksum">
          <summary>查看 SHA-256 校验值<CaretDown size={16} /></summary>
          <code>{apk.sha256}</code>
          <button className="text-button" onClick={copyHash}>
            {copyState === '校验值已复制' ? <Check size={17} /> : <Copy size={17} />}复制校验值
          </button>
          <span className="copy-status" role="status">{copyState}</span>
        </details>
      </div>
      <div className="download-docs">
        {documents.map(({ title, note, Icon, open }) => (
          <button type="button" className="resource-link" key={title} onClick={open}>
            <span className="resource-icon"><Icon size={21} /></span>
            <span><strong>{title}</strong><small>{note}</small></span><ArrowUpRight size={19} />
          </button>
        ))}
        <p className="install-note">1.3.17 起可在「我的 → 版本与更新」里升级。同签名旧版可直接覆盖安装，保留本机数据。</p>
      </div>
    </section>
  );
}

import { readFile, writeFile } from 'node:fs/promises';
import { escapeHtml as esc, renderFilingLinks } from './filing-links.mjs';

const root = new URL('../', import.meta.url);
const privacy = JSON.parse(await readFile(new URL('content/privacy-summary.json', root), 'utf8'));
const sections = privacy.sections.map((section) => `<section id="${esc(section.id)}"><h2>${esc(section.title)}</h2><p>${esc(section.body)}</p>${(section.links ?? []).map((link) => `<p><a href="${esc(link.url)}" rel="noreferrer">${esc(link.label)}</a></p>`).join('')}</section>`).join('\n');
const html = `<!doctype html>
<html lang="zh-CN"><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta name="description" content="小蛙助手隐私说明：了解学校登录、云模型处理、数据保存与删除方式。"><title>隐私说明 · 小蛙助手</title><link rel="canonical" href="${esc(privacy.formalPolicyUrl ?? '')}"><link rel="stylesheet" href="/assets/fonts/misans.css"><style>
*{box-sizing:border-box}body{margin:0;background:#edf5ee;color:#123e4b;font:16px/1.9 'MiSans VF',sans-serif}main{max-width:850px;margin:0 auto;padding:48px 24px 80px}a{color:#075b85;text-underline-offset:4px;overflow-wrap:anywhere}h1{font-size:clamp(30px,6vw,42px);line-height:1.3;margin:35px 0 16px}h2{font-size:23px;line-height:1.5;margin-top:38px}p{white-space:pre-line;overflow-wrap:anywhere}header{padding-bottom:16px;border-bottom:1px solid #bfcec9}.date{font-size:14px;color:#4f676d}section{scroll-margin-top:24px}:focus-visible{outline:3px solid #075b85;outline-offset:4px}
.filing-links{display:flex;flex-wrap:wrap;justify-content:center;gap:6px 24px;margin-top:24px;font-size:14px;text-align:center}
.filing-links a{white-space:nowrap}
</style></head><body><main><nav><a href="/">← 返回小蛙助手官网</a></nav><header><h1>${esc(privacy.title)}</h1><p class="date">更新与生效日期：${esc(privacy.updatedAt)}</p><p>${esc(privacy.intro)}</p><p>${esc(privacy.notice)}</p></header>${sections}<footer><p><a href="/">返回官网</a> · <a href="mailto:211277318@qq.com">联系项目组</a></p>${renderFilingLinks()}</footer></main></body></html>\n`;
await writeFile(new URL('public/privacy.html', root), html);
await writeFile(new URL('public/robots.txt', root), 'User-agent: *\nAllow: /\nDisallow: /api/\nSitemap: https://xn--fiqy8y78zk5k.com/sitemap.xml\n');
await writeFile(new URL('public/sitemap.xml', root), '<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"><url><loc>https://xn--fiqy8y78zk5k.com/</loc></url><url><loc>https://xn--fiqy8y78zk5k.com/privacy.html</loc></url></urlset>\n');
console.log('Prepared public privacy page, robots.txt and sitemap.xml');

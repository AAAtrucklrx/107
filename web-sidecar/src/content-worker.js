import { parentPort, workerData } from 'node:worker_threads';
import TurndownService from 'turndown';
import { gfm } from '@joplin/turndown-plugin-gfm';
import robotsParser from 'robots-parser';
import { boundUtf8 } from './bounded-body.js';

// The conversion rules follow DeepSeek Harness tool-web (MIT), fixed revision
// 22ddee3792402c3e70ec5f86a63c3e3e895a2f60. See THIRD_PARTY_NOTICES.md.
const turndown = new TurndownService({headingStyle:'atx',codeBlockStyle:'fenced',bulletListMarker:'-'});
turndown.use(gfm);
turndown.addRule('nonVisible', {
  filter(node) {
    if (['SCRIPT','STYLE','NOSCRIPT','TEMPLATE','IFRAME','OBJECT','EMBED','SVG','CANVAS','HEAD'].includes(node.nodeName)) return true;
    if (node.hasAttribute('hidden') || node.getAttribute('aria-hidden')?.toLowerCase() === 'true') return true;
    if (node.nodeName === 'INPUT' && node.getAttribute('type')?.toLowerCase() === 'hidden') return true;
    return (node.getAttribute('style') ?? '').split(';').some(declaration => {
      const colon = declaration.indexOf(':');
      if (colon < 0) return false;
      const property = declaration.slice(0,colon).trim().toLowerCase();
      const value = declaration.slice(colon+1).trim().toLowerCase().replace(/\s*!important\s*$/u,'');
      return (property === 'display' && value === 'none') || (property === 'visibility' && ['hidden','collapse'].includes(value));
    });
  }, replacement:() => '',
});

function tableCell(content, index) {
  const escaped = content.trim().replace(/\r?\n/g,'<br>').replace(/\|+/g,'\\|').padEnd(3,' ');
  return `${index === 0 ? '| ' : ' '}${escaped} |`;
}
turndown.addRule('boundedTableCell', {
  filter:['th','td'], replacement:(content,node) => tableCell(content,Array.prototype.indexOf.call(node.parentNode.childNodes,node)),
});
// The DOM implementation rebuilds table.rows on access. Looking it up once
// per row makes conversion quadratic on long official rosters.
const firstRows = new WeakMap();
function firstRow(table) {
  if (!firstRows.has(table)) firstRows.set(table, table.rows?.[0]);
  return firstRows.get(table);
}
turndown.addRule('headedTable', {
  filter(node) {
    if (node.nodeName !== 'TABLE' || node.querySelector('caption')) return false;
    const cells = firstRow(node)?.cells;
    return cells?.length > 0 && Array.from(cells).every(cell => cell.nodeName === 'TH');
  },
  replacement:content => `\n\n${content.trim()}\n\n`,
});
turndown.addRule('boundedTableRow', {
  filter:'tr', replacement(content,node) {
    const section = node.parentElement;
    const table = section?.parentElement;
    const heading = (section?.nodeName === 'THEAD' || (table && firstRow(table) === node)) && Array.from(node.cells ?? []).every(cell=>cell.nodeName==='TH');
    const border = heading ? Array.from(node.cells,(cell,index) => {
      const alignment = (cell.getAttribute('align') || cell.style?.textAlign || '').toLowerCase();
      return tableCell(({left:':---',right:'---:',center:':---:'})[alignment] ?? '---',index);
    }).join('') : '';
    return `\n${content}${border ? `\n${border}` : ''}`;
  },
});
turndown.addRule('safeLinks', {
  filter:'a', replacement(content,node) {
    try {
      const target = new URL(node.getAttribute('href') ?? '', workerData.url);
      if (!['http:','https:'].includes(target.protocol) || target.username || target.password || !content.trim()) return content;
      return `[${content}](<${target.href.replace(/[<>]/g,'')}>)`;
    } catch { return content; }
  },
});
turndown.addRule('imageAltOnly', {filter:'img',replacement:(_content,node)=>node.getAttribute('alt') ?? ''});

const pageNoiseNames = new Set([
  'nav', 'navbar', 'navigation', 'site-nav', 'site-navigation', 'main-nav', 'main-navigation',
  'breadcrumb', 'breadcrumbs', 'footer', 'site-footer', 'page-footer',
]);

function isPageNoise(node) {
  if (['NAV','HEADER','FOOTER','ASIDE'].includes(node.nodeName)) return true;
  if (!['DIV','UL','OL','SECTION'].includes(node.nodeName)) return false;
  const names = `${node.getAttribute('id') ?? ''} ${node.getAttribute('class') ?? ''}`;
  return names.toLowerCase().split(/\s+/u).some(name => pageNoiseNames.has(name));
}

// A conservative lexical bound rejects malformed deep markup before Domino sees it.
// Hard wall time and memory limits are additionally enforced by the parent worker owner.
function safeDepth(html) {
  const stack = [], lower = html.toLowerCase();
  const voids = new Set(['area','base','br','col','embed','hr','img','input','link','meta','param','source','track','wbr']);
  let offset = 0;
  while (offset < html.length) {
    const start = html.indexOf('<',offset);
    if (start < 0) break;
    if (html.startsWith('<!--',start)) { const end=html.indexOf('-->',start+4); if(end<0)break; offset=end+3; continue; }
    let cursor=start+1;
    const closing=html[cursor]==='/'; if(closing)cursor++;
    const nameStart=cursor;
    while (/[a-zA-Z0-9-]/.test(html[cursor] ?? ''))cursor++;
    if(cursor===nameStart || !/[a-zA-Z]/.test(html[nameStart])){offset=start+1;continue;}
    const name=lower.slice(nameStart,cursor);
    let quote;
    for(;cursor<html.length;cursor++){
      const character=html[cursor];
      if(quote){if(character===quote)quote=undefined;}
      else if(character==='"'||character==="'")quote=character;
      else if(character==='>')break;
    }
    if(cursor>=html.length)break;
    if(closing){if(stack.at(-1)===name)stack.pop();}
    else if(!voids.has(name)){
      // HTML does not self-close arbitrary elements; <div/> still grows the DOM.
      stack.push(name); if(stack.length>256)return false;
      if(['script','style','noscript','textarea','title'].includes(name)){
        const prefix=`</${name}`;let end=lower.indexOf(prefix,cursor+1);
        while(end>=0&&!/[\s/>]/.test(lower[end+prefix.length] ?? '>'))end=lower.indexOf(prefix,end+prefix.length);
        if(end<0)break;offset=end;continue;
      }
    }
    offset=cursor+1;
  }
  return true;
}

function markdown(task) {
  if(!safeDepth(task.html))throw new Error('conversion refused');
  const rawTitle=/<title\b[^>]*>([\s\S]*?)<\/title\s*>/i.exec(task.html)?.[1] ?? '';
  const title=turndown.turndown(rawTitle.slice(0,2000)).replace(/\s+/g,' ').trim().slice(0,240);
  let stripPageNoise = true;
  let removedPageNoise = false;
  turndown.addRule('pageNoise', {
    filter:node => stripPageNoise && isPageNoise(node),
    replacement() {
      removedPageNoise = true;
      return '';
    },
  });
  let result = turndown.turndown(task.html);
  if (removedPageNoise) {
    const length = result.replace(/\s+/gu,'').length;
    if (length < 120) {
      // Some sites put the article inside a layout element. Reuse all the safety rules.
      stripPageNoise = false;
      const original = turndown.turndown(task.html);
      if (original.replace(/\s+/gu,'').length > 2 * length) result = original;
    }
  }
  return {title, ...boundUtf8(result, task.maxBytes ?? task.maxChars)};
}

function normalizePath(value) {
  // RFC 9309: compare UTF-8 percent octets, but decode percent-encoded unreserved ASCII.
  return encodeURI(value).replace(/%25/gi,'%').replace(/%[0-9a-f]{2}/gi, encoded => {
    const character=String.fromCharCode(parseInt(encoded.slice(1),16));
    return /[a-zA-Z0-9._~-]/.test(character) ? character : encoded.toUpperCase();
  });
}

function robots(task) {
  const groups=[];let group={agents:[],rules:[],started:false};
  for(const raw of task.contents.split(/\r\n|\r|\n/)){
    const line=raw.split('#',1)[0], colon=line.indexOf(':');
    if(colon<0)continue;
    const key=line.slice(0,colon).trim().toLowerCase(),value=line.slice(colon+1).trim();
    if(key==='user-agent'){
      if(group.started){groups.push(group);group={agents:[],rules:[],started:false};}
      group.agents.push(value.toLowerCase());
    }else{
      group.started=true;
      if(['allow','disallow'].includes(key))group.rules.push(`${key}: ${normalizePath(value)}`);
    }
  }
  groups.push(group);
  const product='xiaowaassistant';
  const scores=groups.map(item=>Math.max(-1,...item.agents.map(agent=>agent==='*'?0:(agent&&product.includes(agent)?agent.length:-1))));
  const best=Math.max(-1,...scores);
  if(best < 0)return true;
  const selected=groups.flatMap((item,index)=>scores[index]===best?item.rules:[]);
  const url=new URL(task.url);
  const normalized=url.origin+normalizePath(url.pathname+url.search);
  return robotsParser(url.origin+'/robots.txt',`User-agent: XiaowaAssistant\n${selected.join('\n')}`).isAllowed(normalized,'XiaowaAssistant') === true;
}

try { parentPort.postMessage({ok:true,result:workerData.kind==='robots'?robots(workerData):markdown(workerData)}); }
catch { parentPort.postMessage({ok:false}); }

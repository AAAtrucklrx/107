import { createActor } from './actor.js';
import { petLine } from '../lines';
import { ambientReaction, isQuestionEasterAction, questionReaction } from '../reactions';
import { petSkins } from '../preferences';
import { icons } from './icons.js';
import { clamp, petBounds, constrain, restoredPoint, relativePoint, gestureIntent, fittedPetSize, dockSideAt, dockedX } from './floating-geometry.mjs';

const icon = name => icons[name] || '';
const positionKey = 'xiaowa.pet.position.v1';
const idleDelay = 60_000;
const ambientInterval = 15 * 60_000;
const comboWindow = 4_000;
const actionButtons = [
  ['headpress', '按按脑袋'], ['poke', '戳戳肚子'], ['hop', '蹦一下'],
  ['sway', '晃一晃'], ['laugh', '开怀大笑'], ['sleep', '眯一会儿'],
  ['look', '打个招呼'], ['celebrate', '开心一下'], ['confused', '歪头看看'],
  ['eat', '去干饭'], ['think', '想一下'], ['blink', '眨眨眼'],
];

/** A single app-contained layer: no system overlay, account data or network APIs. */
export function createFloatingPet(container,{sound=false,reducedMotion=false,skin='classic',onSkin,onSound,onAction,onVisibility,onReducedMotion}={}) {
  let reduced=reducedMotion,enabled=true,currentSound=sound,paused=false,context={view:'home',phase:'idle',question:''},size=126,displaySize=126;
  let saved;try{saved=JSON.parse(localStorage.getItem(positionKey)||'null');}catch{}
  if([100,126,154].includes(saved?.size))size=saved.size;
  let dock = ['left', 'right'].includes(saved?.dock) ? saved.dock : null;
  let currentSkin = skin;
  const layer=document.createElement('div');layer.className='floating-pet-layer';layer.setAttribute('aria-label','应用内奶蛙桌宠');
  layer.dataset.reduced = String(reduced);
  layer.innerHTML=`<div class="pet-island"><div class="pet-bubble" role="status" aria-live="polite" hidden></div><div class="pet-body"></div><div class="pet-grip" aria-hidden="true"></div><button class="pet-more" aria-label="奶蛙互动菜单" title="奶蛙互动菜单">${icon('Settings2')}</button></div><section class="pet-menu" role="dialog" aria-label="奶蛙互动菜单" hidden><header><span>和奶蛙玩一会儿</span><button data-pet="close" aria-label="关闭互动菜单">${icon('X')}</button></header><div class="pet-action-grid">${actionButtons.map(([action,label])=>`<button data-pet-action="${action}">${label}</button>`).join('')}</div><button data-pet="motion" class="pet-motion" hidden>动作已关闭 · 开启动画</button><p class="pet-help">拖到屏边贴住 · 点一下回来<br>双击大笑 · 按头下拉再松开</p><label class="pet-skin">常驻造型<select aria-label="常驻造型" data-pet-skin>${petSkins.map(({id,label})=>`<option value="${id}">${label}</option>`).join('')}</select></label><div class="pet-size"><span>大小</span><button data-size="100">小</button><button data-size="126">中</button><button data-size="154">大</button></div><footer><button class="pet-sound" data-pet="sound" aria-pressed="${sound}">${icon(sound?'Volume2':'VolumeX')}声效${sound?'开':'关'}</button><button data-pet="recall">回到角落</button><button data-pet="hide">收起</button></footer></section>`;
  container.append(layer);
  const island=layer.querySelector('.pet-island'),body=layer.querySelector('.pet-body'),bubble=layer.querySelector('.pet-bubble'),menu=layer.querySelector('.pet-menu'),more=layer.querySelector('.pet-more');
  let position={x:0,y:0},pointer=null,inertia=0,singleTap=0,lastTap=-Infinity,sleepTimer=0,bubbleTimer=0,returnTimer=0,resizeFrame=0,disposed=false,overlaid=false;
  let bubbleText='',restoreFocus;
  let userAction=false,deferredReaction=false,businessBusy=false;
  let deferredFeedback=null,lastNavigationAt=-Infinity,completionCount=0,gradeAction=false;
  const seenFeedback=new Set();
  let comboTaps = [], lastComboEgg = false;
  let lastBounds, cameo, cameoTimer, easterTimer, pendingStage, pendingCue;
  let lastAmbient = -Infinity;
  const actor=createActor(body,{skin, reducedMotion:reduced,onTap:event=>{
    // Screen readers can activate a button without generating pointer events.
    if (event.detail === 0 && !paused && enabled) activate();
  },onAction:action=>{
    if (action !== 'idle') onAction?.(action);
  },onActionEnd:(_action, rest)=>{
    if(gradeAction){gradeAction=false;say(bubbleText,2800);resetSleep();return;}
    if(!userAction)return;
    userAction=false;
    const restore=deferredReaction;deferredReaction=false;
    const feedback=deferredFeedback;deferredFeedback=null;
    if(enabled&&!paused&&!disposed&&!document.hidden&&menu.hidden){if (rest === 'lying' && !restore && !feedback) say(petLine('lying'), 5000);if(restore)restoreContext();if(feedback)playFeedback(feedback);}
    resetSleep();
  }});actor.setSound(sound);
  const actorButton=body.querySelector('button');
  actorButton.setAttribute('aria-describedby','floating-pet-help');
  const help=document.createElement('span');help.className='sr-only';help.id='floating-pet-help';
  help.textContent='方向键移动或贴边，Enter 或空格互动，贴边时可唤回。Shift + F10 打开互动菜单。';
  layer.append(help);
  function viewportWidth() { return container.clientWidth || window.innerWidth; }
  function viewportHeight() { return container.clientHeight || window.innerHeight; }
  function visibleNode(selector){return [...document.querySelectorAll(selector)].find(node=>!node.closest('[hidden]')&&node.getBoundingClientRect().height>0);}
  function dimensions(){
    const rect=container.getBoundingClientRect(),height=container.clientHeight||window.innerHeight;
    const header=visibleNode('.scaffold-header, .login-page__head');
    const top=Math.max(16,header?header.getBoundingClientRect().bottom-rect.top+8:overlaid?68:72);
    const blocker=overlaid?visibleNode('.login-page__primary'):visibleNode('.persistent-chat:not([hidden]) .composer')||visibleNode('.scaffold-tab-bar');
    const bottom=blocker?Math.max(16,rect.bottom-blocker.getBoundingClientRect().top+10):24;
    const available=height-bottom-top;
    return {top,bottom,available,width:fittedPetSize(size,available)};
  }
  function bounds(d = dimensions()) {
    return petBounds(viewportWidth(), viewportHeight(), d.width, d.width * 368 / 288, d.top, d.bottom);
  }
  function persist() {
    try { localStorage.setItem(positionKey, JSON.stringify({ ...relativePoint(position, bounds()), dock, size })); } catch {}
  }
  function paint() {
    const d = dimensions(), b = bounds(d), width = viewportWidth();
    displaySize = d.width;
    if (lastBounds && !pointer && Object.keys(b).some(key => b[key] !== lastBounds[key])) {
      position = restoredPoint(relativePoint(position, lastBounds), b);
    }
    lastBounds = b;
    const draggingFromEdge = pointer?.mode === 'drag' && pointer.startSide;
    const range = draggingFromEdge ? { ...b, minX: dockedX('left', width, displaySize), maxX: dockedX('right', width, displaySize) } : b;
    position = constrain(position, range);
    if (dock) position.x = dockedX(dock, width, displaySize);
    island.dataset.dock = dock ? 'docked-' + dock : 'free';
    island.dataset.side = position.x + displaySize / 2 > width / 2 ? 'right' : 'left';
    island.style.visibility = d.available < 60 ? 'hidden' : '';
    island.style.setProperty('--pet-x', position.x + 'px');
    island.style.setProperty('--pet-y', position.y + 'px');
    island.style.setProperty('--pet-size', displaySize + 'px');
    actorButton.setAttribute('aria-label', dock ? '奶蛙：已贴边，点我回到屏内' : '奶蛙：可拖动，单击互动，双击大笑');
    more.hidden = Boolean(dock);
    placeBubble();
    placeMenu();
    placeCameo();
  }
  function placeBubble() {
    const width = viewportWidth(), bWidth = Math.min(174, width - 20);
    bubble.style.maxWidth = bWidth + 'px';
    const inset = clamp(position.x + displaySize / 2 - bWidth / 2, 9, width - bWidth - 9) - position.x;
    bubble.style.left = inset + 'px';
    const height = bubble.offsetHeight || 46, above = position.y - height - 7 >= 65;
    bubble.style.top = (above ? -height - 7 : displaySize * 368 / 288 + 3) + 'px';
    bubble.dataset.placement = above ? 'above' : 'below';
  }
  function placeMenu() {
    if (menu.hidden) return;
    const width = menu.offsetWidth || 258, height = menu.offsetHeight || 300;
    menu.style.left = clamp(position.x + displaySize / 2 - width / 2, 10, viewportWidth() - width - 10) + 'px';
    const y = position.y > height + 72 ? position.y - height - 8 : position.y + displaySize * 368 / 288 + 9;
    menu.style.top = clamp(y, 67, viewportHeight() - height - 12) + 'px';
  }
  function say(text, duration = 3500, sticky = false) {
    clearTimeout(bubbleTimer);
    clearTimeout(returnTimer);
    if (!enabled || disposed) return;
    bubble.textContent = text;
    bubbleText = text;
    bubble.hidden = false;
    placeBubble();
    if (!sticky) bubbleTimer = setTimeout(() => {
      bubble.hidden = true;
      if (context.phase === 'working') returnTimer = setTimeout(() => taskReaction(false), 800);
    }, duration);
  }
  function clearCameo() {
    clearTimeout(cameoTimer);
    cameo?.remove();
    cameo = null;
  }
  function placeCameo() {
    if (!cameo) return;
    const right = island.dataset.side === 'right', width = viewportWidth();
    const extent = Math.min(70, displaySize * .55), height = extent;
    const x = cameo.dataset.cameo === 'mouse'
      ? (right ? width - extent : 0)
      : (right ? position.x - extent * .8 : position.x + displaySize - extent * .2);
    cameo.style.width = extent + 'px';
    cameo.style.left = clamp(x, 0, width - extent) + 'px';
    cameo.style.top = clamp(position.y + displaySize * .6, lastBounds.minY, lastBounds.maxY + displaySize * 368 / 288 - height) + 'px';
    cameo.style.setProperty('--cameo-entry', (right ? 1 : -1) * (cameo.dataset.cameo === 'mouse' ? 100 : 25) + '%');
  }
  function showCameo(kind, voiced, automatic = false) {
    clearCameo();
    const duration = kind === 'egg' ? 2500 : 2000;
    cameo = document.createElement('img');
    cameo.alt = '';
    cameo.setAttribute('aria-hidden', 'true');
    cameo.draggable = false;
    cameo.className = 'pet-cameo';
    cameo.dataset.cameo = kind;
    cameo.src = new URL(import.meta.env.BASE_URL + 'naiwa/cameos/' + kind + '.webp', document.baseURI).href;
    cameo.style.setProperty('--cameo-duration', duration + 'ms');
    layer.append(cameo);
    placeCameo();
    if (voiced && currentSound) actor.playCameoSound(kind, { automatic });
    cameoTimer = setTimeout(clearCameo, duration);
  }

  function tryBusinessCameo(kind) {
    if (!kind || userAction || Math.random() >= .3) return false;
    showCameo(kind, true, true);
    return true;
  }

  function available() {
    return enabled && !paused && !disposed && !document.hidden && menu.hidden;
  }
  function resetSleep() {
    clearTimeout(sleepTimer);
    if (available() && !businessBusy && context.phase !== 'working' && !overlaid) {
      sleepTimer = setTimeout(idleReaction, idleDelay);
    }
  }
  function idleReaction() {
    if (!available() || dock || pointer || gradeAction || userAction || businessBusy || overlaid || context.phase === 'working') return;
    const now = performance.now();
    const scene = now - lastAmbient >= ambientInterval ? ambientReaction(new Date()) : null;
    if (scene) {
      lastAmbient = now;
      actor.play(scene.action, { silent: true, automatic: true, ...(scene.skin && { skin: scene.skin }) });
      if (scene.cameo && Math.random() < .3) showCameo(scene.cameo, false);
      say(scene.message);
    } else if (!['sleep', 'lying'].includes(actorButton.dataset.action)) {
      actor.play('sleep', { silent: true });
      say(petLine('sleep'));
    }
    sleepTimer = setTimeout(idleReaction, ambientInterval);
  }
  function clearEaster() {
    clearTimeout(easterTimer);
    easterTimer = 0;
    pendingStage = pendingCue = null;
  }
  function interrupt({ hold = false } = {}) {
    gradeAction = userAction = deferredReaction = false;
    deferredFeedback = null;
    clearEaster();
    clearCameo();
    comboTaps = [];
    lastTap = -Infinity;
    if (pointer) {
      const id = pointer.id;
      dock = pointer.startSide;
      position = { x: pointer.x, y: pointer.y };
      pointer = null;
      paint();
      try { if (actorButton.hasPointerCapture(id)) actorButton.releasePointerCapture(id); } catch {}
    }
    island.classList.remove('is-grabbing');
    cancelAnimationFrame(inertia);
    inertia = 0;
    clearTimeout(singleTap);
    clearTimeout(sleepTimer);
    if (hold) actor.hold({ stopSound: true });
    else actor.stop();
    body.style.transform = '';
  }
  function beginInteraction() {
    if (pendingStage) deferredReaction = true;
    if (pendingCue) deferredFeedback = pendingCue;
    clearEaster();
    gradeAction = false;
    userAction = true;
    deferredReaction ||= context.phase === 'working' || Boolean(context.login);
  }
  function wake(explicit = false) {
    comboTaps = [];
    gradeAction = false;
    deferredFeedback = null;
    const restore = deferredReaction || context.phase === 'working' || Boolean(context.login);
    userAction = deferredReaction = false;
    actor.wake({ silent: !explicit });
    actor.resume();
    if (restore) restoreContext();
    resetSleep();
  }
  function performManual(action, { explicit = true, line = action, silent = !explicit, sound } = {}) {
    cancelAnimationFrame(inertia);
    clearTimeout(singleTap);
    closeMenu();
    if (explicit) beginInteraction();
    actor.play(action, { silent, ...(sound && { sound }) });
    say(petLine(line), action === 'sleep' ? 4000 : 3300);
    resetSleep();
  }
  // Count actual releases, including a rapid pair that also earned a double-tap laugh.
  function recordTouch() {
    const now = performance.now();
    comboTaps = comboTaps.filter(time => now - time <= comboWindow);
    comboTaps.push(now);
    if (comboTaps.length < 5) return false;
    comboTaps = [];
    lastTap = -Infinity;
    lastComboEgg = !lastComboEgg && Math.random() < 1 / 3;
    if (lastComboEgg) {
      performManual('look', { line: 'comboEgg', silent: true });
      showCameo('egg', true);
    } else {
      performManual('laugh', { line: 'combo' });
    }
    return true;
  }
  function run(action, explicit = true) {
    if (paused || disposed || document.hidden || (!explicit && (userAction || gradeAction))) return;
    if (!enabled) show();
    if (explicit) {
      if (action === 'headpress' || action === 'poke') {
        if (recordTouch()) return;
      } else comboTaps = [];
    }
    performManual(action, { explicit });
  }
  function undock() {
    comboTaps = [];
    dock = null;
    paint();
    persist();
    performManual('hop', { line: 'undock', sound: 'undock' });
  }
  function activate(head = false) {
    if (dock) { undock(); return; }
    if (['lying', 'sleep'].includes(actorButton.dataset.action)) {
      wake(true);
      say(petLine('wake'));
      return;
    }
    run(head ? 'headpress' : 'poke');
  }
  function closeMenu(){if(menu.hidden)return;menu.hidden=true;if(restoreFocus?.isConnected)restoreFocus.focus({preventScroll:true});restoreFocus=null;if(enabled&&!paused&&!document.hidden){actor.resume();restoreContext();}resetSleep();}
  function openMenu(){if(paused)return;if(!enabled)show();interrupt({ hold: true });menu.hidden=false;restoreFocus=document.activeElement;updateMenu();placeMenu();menu.querySelector('button')?.focus({preventScroll:true});}
  function updateMenu(){menu.querySelector('[data-pet-skin]').value=currentSkin;menu.querySelector('[data-pet="motion"]').hidden=!reduced;menu.querySelectorAll('[data-size]').forEach(node=>node.setAttribute('aria-pressed',String(Number(node.dataset.size)===size)));const node=menu.querySelector('.pet-sound');node.innerHTML=`${icon(currentSound?'Volume2':'VolumeX')}声效${currentSound?'开':'关'}`;node.setAttribute('aria-pressed',String(currentSound));}
  function tap(event) {
    if (dock || ['lying', 'sleep'].includes(actorButton.dataset.action)) {
      lastTap = -Infinity;
      activate();
      return;
    }
    if (recordTouch()) return;
    const now = performance.now();
    if (now - lastTap < 250) {
      lastTap = -Infinity;
      performManual('laugh');
      return;
    }
    lastTap = now;
    const rect = actorButton.getBoundingClientRect();
    const head = event.clientY - rect.top < rect.height * .36;
    singleTap = setTimeout(() => performManual(head ? 'headpress' : 'poke'), 250);
  }
  function pointerDown(event) {
    if (event.button !== 0 || pointer || disposed || paused || !enabled) return;
    if (event.isTrusted) unlockAudio();
    closeMenu();
    cancelAnimationFrame(inertia);
    clearTimeout(sleepTimer);
    const rect = actorButton.getBoundingClientRect();
    pointer = {
      id: event.pointerId, sx: event.clientX, sy: event.clientY, x: position.x, y: position.y,
      lastX: event.clientX, lastY: event.clientY, lastTime: performance.now(), vx: 0, vy: 0,
      mode: 'pending', startSide: dock, head: !dock && event.clientY - rect.top < rect.height * .36,
    };
    actorButton.setPointerCapture?.(event.pointerId);
  }
  function pointerMove(event) {
    if (!pointer || event.pointerId !== pointer.id) return;
    const dx = event.clientX - pointer.sx, dy = event.clientY - pointer.sy;
    if (pointer.mode === 'pending') {
      pointer.mode = gestureIntent(dx, dy, pointer.head);
      if (pointer.mode === 'pending') return;
      lastTap = -Infinity;
      clearTimeout(singleTap);
      beginInteraction();
      actor.hold();
      island.classList.add('is-grabbing');
      if (pointer.mode === 'drag') {
        comboTaps = [];
        dock = null;
        actor.playSound('drag');
        say(petLine('drag'), 1500);
      } else {
        say(petLine('headpress'));
      }
    }
    event.preventDefault();
    if (pointer.mode === 'head') {
      actor.pressHead(clamp(dy / 70, 0, 1));
      return;
    }
    const now = performance.now(), dt = Math.max(8, now - pointer.lastTime);
    pointer.vx = (event.clientX - pointer.lastX) / dt;
    pointer.vy = (event.clientY - pointer.lastY) / dt;
    pointer.lastX = event.clientX;
    pointer.lastY = event.clientY;
    pointer.lastTime = now;
    position = { x: pointer.x + dx, y: pointer.y + dy };
    body.style.transform = reduced ? '' : 'rotate(' + clamp(pointer.vx * 7, -11, 11) + 'deg)';
    paint();
  }
  function land() {
    inertia = 0;
    paint();
    persist();
    actor.resume();
    actor.play('hop', { sound: dock ? 'dock' : 'land' });
    say(petLine(dock ? 'dock' : 'hop'), 2200);
    resetSleep();
  }
  function settle(vx, vy) {
    let last = performance.now();
    function tick(now) {
      if (!available()) return;
      const dt = Math.min(25, now - last);
      last = now;
      const next = { x: position.x + vx * dt, y: position.y + vy * dt };
      position = constrain(next, bounds());
      if (next.x !== position.x) vx *= -.25;
      if (next.y !== position.y) vy *= -.25;
      vx *= Math.pow(.84, dt / 16);
      vy *= Math.pow(.84, dt / 16);
      paint();
      if (Math.abs(vx) + Math.abs(vy) > .035) inertia = requestAnimationFrame(tick);
      else land();
    }
    inertia = requestAnimationFrame(tick);
  }
  function pointerEnd(event, cancelled = false) {
    if (!pointer || event.pointerId !== pointer.id) return;
    const ended = pointer;
    pointer = null;
    island.classList.remove('is-grabbing');
    body.style.transform = '';
    try { if (actorButton.hasPointerCapture(event.pointerId)) actorButton.releasePointerCapture(event.pointerId); } catch {}
    if (cancelled) {
      dock = ended.startSide;
      position = { x: ended.x, y: ended.y };
      wake(); paint(); persist();
      return;
    }
    if (event.isTrusted) unlockAudio();
    if (ended.mode === 'head') {
      const combo = recordTouch();
      if (!combo) actor.releaseHead({ silent: false });
      resetSleep();
      return;
    }
    if (ended.mode === 'drag') {
      dock = dockSideAt(position.x, viewportWidth(), displaySize);
      const recent = performance.now() - ended.lastTime < 100;
      const vx = recent ? clamp(ended.vx, -1.7, 1.7) : 0;
      const vy = recent ? clamp(ended.vy, -1.7, 1.7) : 0;
      if (!dock && !reduced && Math.abs(vx) + Math.abs(vy) > .1) settle(vx, vy);
      else land();
      return;
    }
    tap(event);
  }
  function pointerCancel(event){pointerEnd(event,true);}
  function followGaze(event){if(pointer||!enabled||paused||document.hidden||event.pointerType==='touch'||!menu.hidden)return;const rect=actorButton.getBoundingClientRect();if(event.clientX>=rect.left&&event.clientX<=rect.right&&event.clientY>=rect.top&&event.clientY<=rect.bottom){actor.releaseGaze();return;}actor.lookAt(clamp((event.clientX-rect.left-rect.width/2)/180,-1,1),clamp((event.clientY-rect.top-rect.height*.2)/180,-1,1));}
  function updateBusinessBusy(value,preserveAction){
    if(preserveAction&&businessBusy===value)return;
    businessBusy=value;
    if(preserveAction)actor.setBusy(value,{preserveAction:true});
    else actor.setBusy(value);
  }
  function reactionAllowed(animate,busy){
    if(userAction){deferredReaction=true;updateBusinessBusy(busy,true);return false;}
    updateBusinessBusy(busy,!animate);
    return animate;
  }
  function taskReaction(animate = true, guest) {
    if (!available()) return;
    const phase = context.phase;
    const perform = reactionAllowed(animate && !context.feedbackPending, phase === 'working');
    if (phase === 'working') {
      clearTimeout(sleepTimer);
      const fallback = !context.message || !context.action ? questionReaction(context.question || '') : null;
      if (perform) actor.play(context.action || fallback?.action || 'think', {
        silent: true, ...(context.skin && { skin: context.skin }),
      });
      const peek = tryBusinessCameo(guest);
      say((peek && guest === 'mouse' ? petLine('mouse') : context.message || fallback?.message) || petLine('think'), 0, true);
    } else if (phase === 'error') {
      if (perform) actor.play('confused', { silent: true });
      say(context.message || petLine('error'), 5000);
      resetSleep();
    } else if (phase === 'done') {
      if (perform) actor.play('celebrate', { silent: true });
      say(context.message || petLine('complete'), 2800);
      resetSleep();
    } else if (phase === 'cancelled') {
      if (perform) actor.wake();
      say(petLine('cancelled'), 2600);
      resetSleep();
    } else {
      if (perform && context.action === 'eat') actor.play('eat', { silent: true, skin: context.skin || 'slacker' });
      else if (perform) actor.wake();
      if (context.message) say(context.message, 3500);
      resetSleep();
    }
  }
  function loginReaction(animate = true) {
    if (!available()) return;
    const login = context.login;
    if (reactionAllowed(animate, ['opening', 'school', 'sync'].includes(login))) {
      actor.play(login === 'welcome' ? 'celebrate' : login === 'error' ? 'confused' : 'think', { silent: true });
    }
    say(petLine(login === 'error' ? 'loginError' : login), 0, true);
    clearTimeout(sleepTimer);
  }
  function restoreContext() {
    if (context.login) loginReaction();
    else taskReaction();
  }
  function playFeedback(feedback) {
    gradeAction = feedback.kind === 'grade';
    const action = gradeAction ? 'laugh' : feedback.action || (feedback.kind === 'complete'
      ? ['celebrate', 'hop', 'sway'][completionCount++ % 3] : feedback.kind === 'error' ? 'confused' : 'look');
    actor.play(action, {
      silent: false, automatic: true,
      ...(feedback.kind === 'complete' && action !== 'celebrate' && { sound: 'celebrate' }),
      ...(gradeAction && { replaceAutomatic: true }), ...(feedback.skin && { skin: feedback.skin }),
    });
    if (feedback.kind === 'question') {
      say(feedback.message || context.message || petLine('think'), 0, true);
      if (isQuestionEasterAction(action)) {
        // Streaming stage updates can arrive immediately after the question's Easter egg.
        clearEaster();
        easterTimer = setTimeout(() => {
          const stage = pendingStage, cue = pendingCue;
          clearEaster();
          if (!stage || !available()) return;
          if (context.phase === 'working') taskReaction(true, stage.guest);
          else {
            if (cue) playFeedback(cue);
            else taskReaction();
            tryBusinessCameo(stage.guest);
          }
        }, 1800);
      }
    } else {
      say(feedback.message || petLine(feedback.kind), 2800, gradeAction);
    }
    resetSleep();
  }
  function feedback(value){
    if(!value||typeof value.id!=='string'||!['question','complete','error','navigate','grade'].includes(value.kind))return;
    const key=`${value.kind}:${value.id}`;
    if(seenFeedback.has(key))return;
    seenFeedback.add(key);if(seenFeedback.size>128)seenFeedback.delete(seenFeedback.values().next().value);
    if(!enabled||paused||disposed||document.hidden||!menu.hidden||context.login)return;
    if (easterTimer) {
      if (value.kind === 'question') clearEaster();
      else if (value.kind === 'complete' || value.kind === 'error') {
        pendingStage ||= {};
        pendingCue = value;
        return;
      } else return;
    }
    // Grade reactions never wait behind a query/manual action or share the navigation throttle.
    if(value.kind==='grade'&&(context.phase==='working'||businessBusy||userAction||gradeAction))return;
    if(value.kind==='navigate'){
      if(context.phase==='working'||userAction||gradeAction||performance.now()-lastNavigationAt<1800)return;
      lastNavigationAt=performance.now();
    }
    if(userAction){deferredFeedback=value;return;}
    playFeedback(value);
  }
  function unlockAudio(){if(enabled&&!paused&&!disposed&&!document.hidden)actor.unlockAudio();}
  function setContext(next) {
    const previous = context;
    const phaseChanged = next.phase !== undefined && next.phase !== previous.phase;
    context = { ...previous, ...(phaseChanged && { action: undefined, skin: undefined, cameo: undefined, feedbackPending: false }), ...next };
    overlaid = Boolean(context.login);
    paint();
    if (!available()) return;
    if (gradeAction) {
      if (!context.login && !phaseChanged) return;
      gradeAction = false;
    }
    if (context.login) {
      clearEaster();
      clearCameo();
      loginReaction(previous.login !== context.login);
      return;
    }
    const enteredCameo = context.cameo !== previous.cameo || phaseChanged ? context.cameo : undefined;
    const sceneChanged = previous.action !== context.action || previous.skin !== context.skin || Boolean(enteredCameo);
    if (easterTimer && ['working', 'done', 'error'].includes(context.phase)) {
      // Cache hits can finish in the very same task as the question event.
      // Update the business state now, then present the newest cue once the egg was visible.
      updateBusinessBusy(context.phase === 'working', true);
      pendingStage = { guest: enteredCameo || pendingStage?.guest };
      return;
    }
    if (phaseChanged) clearEaster();
    if (phaseChanged || previous.question !== context.question || previous.view !== context.view ||
        previous.login || previous.message !== context.message || sceneChanged) {
      taskReaction(phaseChanged || Boolean(previous.login) || sceneChanged, enteredCameo);
      if (context.phase === 'idle' && !context.message) {
        say(petLine(context.view === 'academic' ? 'academic' : context.view === 'profile' ? 'profile' : 'idle'), 2700);
      }
    }
  }
  function show(){if(enabled)return;enabled=true;onVisibility?.(true);island.hidden=false;layer.dataset.hidden='false';paint();if(paused)return;actor.resume();restoreContext();resetSleep();}
  function hide(){if(!enabled)return;closeMenu();enabled=false;onVisibility?.(false);interrupt();island.hidden=true;bubble.hidden=true;layer.dataset.hidden='true';onAction?.('hidden');}
  function greet(){if(!enabled||paused||disposed||document.hidden)return;run('look');}
  function summon() {
    show();
    closeMenu();
    if (available()) interrupt({ hold: true });
    dock = null;
    position = { x: bounds().maxX, y: bounds().maxY };
    paint();
    persist();
    if (!available()) return;
    beginInteraction();
    actor.play('hop', { sound: 'recall' });
    say(petLine('recall'), 2600);
    resetSleep();
  }
  function resize(){cancelAnimationFrame(resizeFrame);resizeFrame=requestAnimationFrame(()=>{if(disposed)return;paint();});}
  function setSound(value){currentSound=Boolean(value);actor.setSound(currentSound);updateMenu();}
  function setSkin(value, { manual = false } = {}) {
    if (currentSkin === value || !petSkins.some(({ id }) => id === value)) return;
    currentSkin = value;
    actor.setSkin(value);
    if (manual && currentSound && enabled && !paused && !disposed && !document.hidden) actor.playSound('skin');
    updateMenu();
  }
  function changeSkin(event) {
    if (event.target.matches('[data-pet-skin]')) {
      setSkin(event.target.value, { manual: true });
      onSkin?.(currentSkin);
    }
  }
  function setReducedMotion(value){if(reduced===Boolean(value))return;if(gradeAction){gradeAction=false;say(bubbleText,2800);}deferredFeedback=null;const restore=deferredReaction;userAction=false;deferredReaction=false;reduced=Boolean(value);layer.dataset.reduced=String(reduced);cancelAnimationFrame(inertia);actor.setReducedMotion(reduced);body.style.transform='';updateMenu();paint();if(restore)restoreContext();}
  function setPaused(value){if(paused===value)return;paused=value;layer.inert=value;if(value){restoreFocus=null;menu.hidden=true;interrupt();}else if(enabled&&menu.hidden){actor.resume();restoreContext();resetSleep();}}
  function keyboard(event) {
    if (event.target !== actorButton || !available()) return;
    if (event.key === 'ContextMenu' || event.key === 'F10' && event.shiftKey) {
      event.preventDefault();
      openMenu();
      return;
    }
    if (event.key === ' ' || event.key === 'Enter') {
      event.preventDefault();
      if (!event.repeat) activate();
      return;
    }
    const dir = { ArrowLeft: [-12,0], ArrowRight: [12,0], ArrowUp: [0,-12], ArrowDown: [0,12] }[event.key];
    if (!dir) return;
    event.preventDefault();
    if (dock && dir[0]) {
      if ((dock === 'left') === (dir[0] > 0)) undock();
      return;
    }
    position = { x: position.x + dir[0], y: position.y + dir[1] };
    if (dir[0]) {
      const side = dockSideAt(position.x, viewportWidth(), displaySize);
      if (side && ((side === 'left') === (dir[0] < 0))) {
        dock = side;
        actor.playSound('dock');
        say(petLine('dock'));
      }
    }
    paint();
    persist();
    resetSleep();
  }
  const clickMenu=event=>{const action=event.target.closest('[data-pet-action]')?.dataset.petAction;if(action){run(action);return;}const scale=event.target.closest('[data-size]')?.dataset.size;if(scale){size=Number(scale);paint();persist();updateMenu();return;}const command=event.target.closest('[data-pet]')?.dataset.pet;if(command==='motion'){onReducedMotion?.(false);setReducedMotion(false);}if(command==='close')closeMenu();if(command==='hide')hide();if(command==='recall')summon();if(command==='sound'){const next=!currentSound;onSound?.(next);setSound(next);if(next)greet();}};
  const menuKeys=event=>{if(event.key==='Escape'){event.preventDefault();event.stopPropagation();closeMenu();}if(event.key==='Tab'){const nodes=[...menu.querySelectorAll('button:not([hidden]), select')],first=nodes[0],last=nodes[nodes.length-1];if(event.shiftKey&&document.activeElement===first){event.preventDefault();last.focus();}else if(!event.shiftKey&&document.activeElement===last){event.preventDefault();first.focus();}}};
  const outside=event=>{if(!menu.hidden&&!menu.contains(event.target)&&!island.contains(event.target))closeMenu();};
  const contextMenu=event=>{event.preventDefault();openMenu();};
  const visible=()=>{if(document.hidden){interrupt();}else if(enabled&&!paused&&menu.hidden){actor.resume();restoreContext();resetSleep();}};
  actorButton.addEventListener('pointerdown',pointerDown);actorButton.addEventListener('pointermove',pointerMove);actorButton.addEventListener('pointerup',pointerEnd);actorButton.addEventListener('pointercancel',pointerCancel);actorButton.addEventListener('lostpointercapture',pointerCancel);actorButton.addEventListener('contextmenu',contextMenu);actorButton.addEventListener('keydown',keyboard);more.addEventListener('click',openMenu);menu.addEventListener('click',clickMenu);menu.addEventListener('change',changeSkin);menu.addEventListener('keydown',menuKeys);document.addEventListener('pointermove',followGaze);document.addEventListener('pointerdown',outside);document.addEventListener('visibilitychange',visible);
  const observer=new ResizeObserver(resize);observer.observe(container);
  let observedComposer=null;
  function layout(){const next=visibleNode('.persistent-chat:not([hidden]) .composer');if(next!==observedComposer){if(observedComposer)observer.unobserve(observedComposer);observedComposer=next;if(next)observer.observe(next);}resize();}
  const layoutObserver=new MutationObserver(records=>{if(records.some(record=>!layer.contains(record.target)))layout();});
  layoutObserver.observe(document.body,{childList:true,subtree:true,attributes:true,attributeFilter:['hidden','data-workspace']});layout();
  const b=bounds();position=saved?restoredPoint(saved,b):{x:b.maxX,y:b.maxY};paint();say(petLine('moveTip'),4500);resetSleep();
  return {setContext,feedback,unlockAudio,setSound,setSkin,setReducedMotion,show,hide,summon,greet,openMenu,closeMenu,setPaused,play:run,say,setBusy(value){updateBusinessBusy(Boolean(value),userAction);resetSleep();},destroy(){if(disposed)return;disposed=true;interrupt();clearTimeout(bubbleTimer);clearTimeout(returnTimer);cancelAnimationFrame(resizeFrame);observer.disconnect();layoutObserver.disconnect();actor.destroy();document.removeEventListener('pointermove',followGaze);document.removeEventListener('pointerdown',outside);document.removeEventListener('visibilitychange',visible);layer.remove();}};
}

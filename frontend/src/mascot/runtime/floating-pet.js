import { createActor } from './actor.js';
import { icons } from './icons.js';
import { clamp, petBounds, constrain, restoredPoint, relativePoint, gestureIntent, fittedPetSize } from './floating-geometry.mjs';

const icon = name => icons[name] || '';
const hints = {poke:'哎呀，肚子有点痒。',headpress:'被你按扁啦，弹回来！',hop:'蹦一下，精神起来。',sway:'晃晃悠悠，也挺好。',laugh:'哈哈哈哈，让我笑一会儿。',look:'我在看你呀。',blink:'收到，眨眼确认。',sleep:'我眯一会儿，点我就醒。',think:'让我想一想。',celebrate:'好啦，给你一个小蹦跶。',confused:'嗯？我再看看。',lying:'笑不动了…点我扶一下。'};

/** A single app-contained layer: no system overlay, account data or network APIs. */
export function createFloatingPet(container,{sound=false,reducedMotion=false,onSound,onAction,onVisibility,onReducedMotion}={}) {
  let reduced=reducedMotion,enabled=true,currentSound=sound,paused=false,context={view:'home',phase:'idle',question:''},size=126,displaySize=126;
  let saved;try{saved=JSON.parse(localStorage.getItem('xiaowa.pet.position.v1')||'null');}catch{}
  if([100,126,154].includes(saved?.size))size=saved.size;
  const layer=document.createElement('div');layer.className='floating-pet-layer';layer.setAttribute('aria-label','应用内奶蛙桌宠');
  layer.innerHTML=`<div class="pet-island"><div class="pet-bubble" role="status" aria-live="polite" hidden></div><div class="pet-body"></div><div class="pet-grip" aria-hidden="true"></div><button class="pet-more" aria-label="奶蛙互动菜单" title="奶蛙互动菜单">${icon('Settings2')}</button></div><section class="pet-menu" role="dialog" aria-label="奶蛙互动菜单" hidden><header><span>和奶蛙玩一会儿</span><button data-pet="close" aria-label="关闭互动菜单">${icon('X')}</button></header><div class="pet-action-grid">${[['headpress','按按脑袋'],['poke','戳戳肚子'],['hop','蹦一下'],['sway','晃一晃'],['laugh','开怀大笑'],['sleep','眯一会儿'],['look','打个招呼'],['celebrate','开心一下'],['confused','歪头看看']].map(([action,label])=>`<button data-pet-action="${action}">${label}</button>`).join('')}</div><button data-pet="motion" class="pet-motion" hidden>动作已关闭 · 开启动画</button><p class="pet-help">按住身体拖动 · 双击大笑<br>按头向下拉，再松开试试</p><div class="pet-size"><span>大小</span><button data-size="100">小</button><button data-size="126">中</button><button data-size="154">大</button></div><footer><button class="pet-sound" data-pet="sound" aria-pressed="${sound}">${icon(sound?'Volume2':'VolumeX')}声效${sound?'开':'关'}</button><button data-pet="recall">回到角落</button><button data-pet="hide">收起</button></footer></section>`;
  container.append(layer);
  const island=layer.querySelector('.pet-island'),body=layer.querySelector('.pet-body'),bubble=layer.querySelector('.pet-bubble'),menu=layer.querySelector('.pet-menu'),more=layer.querySelector('.pet-more');
  let position={x:0,y:0},pointer=null,inertia=0,singleTap=0,lastTap=0,sleepTimer=0,bubbleTimer=0,returnTimer=0,resizeFrame=0,disposed=false,overlaid=false,lastMoveTime=0;
  let bubbleText='',stickyBubble=false,restoreFocus;
  let userAction=false,deferredReaction=false,businessBusy=false;
  let deferredFeedback=null,lastNavigationAt=-Infinity,completionCount=0,gradeAction=false;
  const seenFeedback=new Set();
  const actor=createActor(body,{reducedMotion:reduced,onTap:()=>{},onAction:action=>{
    if(action==='idle')return;
    if(!gradeAction&&hints[action])say(hints[action],action==='sleep'?4000:action==='lying'?5000:3300);
    onAction?.(action);
  },onActionEnd:()=>{
    if(gradeAction){gradeAction=false;say(bubbleText,2800);resetSleep();return;}
    if(!userAction)return;
    userAction=false;
    const restore=deferredReaction;deferredReaction=false;
    const feedback=deferredFeedback;deferredFeedback=null;
    if(enabled&&!paused&&!disposed&&!document.hidden&&menu.hidden){if(restore)restoreContext();if(feedback)playFeedback(feedback);}
    resetSleep();
  }});actor.setSound(sound);
  const actorButton=body.querySelector('button');actorButton.setAttribute('aria-label','奶蛙：可拖动，单击互动，双击大笑');actorButton.setAttribute('aria-describedby','floating-pet-help');
  const help=document.createElement('span');help.className='sr-only';help.id='floating-pet-help';help.textContent='方向键移动奶蛙，Enter 互动；使用旁边的互动菜单选择动作。';layer.append(help);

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
  function bounds(){const d=dimensions();return petBounds(container.clientWidth||window.innerWidth,container.clientHeight||window.innerHeight,d.width,d.width*368/288,d.top,d.bottom);}
  function persist(){try{localStorage.setItem('xiaowa.pet.position.v1',JSON.stringify({...relativePoint(position,bounds()),size}));}catch{}}
  function paint(){const d=dimensions();displaySize=d.width;island.style.visibility=d.available<60?'hidden':'';position=constrain(position,bounds());island.style.setProperty('--pet-x',`${position.x}px`);island.style.setProperty('--pet-y',`${position.y}px`);island.style.setProperty('--pet-size',`${displaySize}px`);island.dataset.side=position.x+displaySize/2>container.clientWidth/2?'right':'left';placeBubble();placeMenu();}
  function placeBubble(){const bWidth=Math.min(174,container.clientWidth-20);bubble.style.maxWidth=`${bWidth}px`;const relativeX=clamp(position.x+displaySize/2-bWidth/2,9,container.clientWidth-bWidth-9)-position.x;bubble.style.left=`${relativeX}px`;const height=bubble.offsetHeight||46;const above=position.y-height-7>=65;bubble.style.top=above?`${-height-7}px`:`${displaySize*368/288+3}px`;bubble.dataset.placement=above?'above':'below';}
  function placeMenu(){if(menu.hidden)return;const width=menu.offsetWidth||258,height=menu.offsetHeight||270;menu.style.left=`${clamp(position.x+displaySize/2-width/2,10,container.clientWidth-width-10)}px`;const y=position.y>height+72?position.y-height-8:position.y+displaySize*368/288+9;menu.style.top=`${clamp(y,67,container.clientHeight-height-80)}px`;}
  function say(text,duration=3500,sticky=false){clearTimeout(bubbleTimer);clearTimeout(returnTimer);if(!enabled||disposed)return;bubble.textContent=text;bubbleText=text;stickyBubble=sticky;bubble.hidden=false;placeBubble();if(!sticky)bubbleTimer=setTimeout(()=>{bubble.hidden=true;if(context.phase==='working')returnTimer=setTimeout(()=>taskReaction(false),800);},duration);}
  function resetSleep(){clearTimeout(sleepTimer);if(!enabled||paused||context.phase==='working'||overlaid)return;sleepTimer=setTimeout(()=>{if(document.hidden||disposed||pointer||!menu.hidden)return;actor.play('sleep',{silent:true});say('我眯一会儿，叫我就好。',3500);},60000);}
  function interrupt(){gradeAction=false;userAction=false;deferredReaction=false;deferredFeedback=null;if(pointer){const id=pointer.id;pointer=null;try{if(actorButton.hasPointerCapture(id))actorButton.releasePointerCapture(id);}catch{}}island.classList.remove('is-grabbing');cancelAnimationFrame(inertia);inertia=0;clearTimeout(singleTap);clearTimeout(sleepTimer);actor.stop();body.style.transform='';}
  function beginInteraction(){gradeAction=false;userAction=true;deferredReaction=deferredReaction||context.phase==='working'||Boolean(context.login);}
  function wake(explicit=false){gradeAction=false;deferredFeedback=null;const restore=deferredReaction||context.phase==='working'||Boolean(context.login);userAction=false;deferredReaction=false;actor.wake({silent:!explicit});actor.resume();if(restore)restoreContext();resetSleep();}
  function run(action,explicit=true){if(paused||disposed||document.hidden||(!explicit&&(userAction||gradeAction)))return;gradeAction=false;if(!enabled)show();cancelAnimationFrame(inertia);clearTimeout(singleTap);closeMenu();if(explicit)beginInteraction();actor.play(action,{silent:!explicit});resetSleep();}
  function closeMenu(){if(menu.hidden)return;menu.hidden=true;if(restoreFocus?.isConnected)restoreFocus.focus({preventScroll:true});restoreFocus=null;if(enabled&&!paused&&!document.hidden){actor.resume();restoreContext();}resetSleep();}
  function openMenu(){if(paused)return;if(!enabled)show();interrupt();menu.hidden=false;restoreFocus=document.activeElement;updateMenu();placeMenu();menu.querySelector('button')?.focus({preventScroll:true});}
  function updateMenu(){menu.querySelector('[data-pet="motion"]').hidden=!reduced;menu.querySelectorAll('[data-size]').forEach(node=>node.setAttribute('aria-pressed',String(Number(node.dataset.size)===size)));const node=menu.querySelector('.pet-sound');node.innerHTML=`${icon(currentSound?'Volume2':'VolumeX')}声效${currentSound?'开':'关'}`;node.setAttribute('aria-pressed',String(currentSound));}
  function tap(event){const now=performance.now();if(lastTap>0&&now-lastTap<330){clearTimeout(singleTap);lastTap=0;run('laugh');return;}lastTap=now;const rect=actorButton.getBoundingClientRect(),head=event.clientY?event.clientY-rect.top<rect.height*.36:false;singleTap=setTimeout(()=>{const current=actorButton.dataset.action;if(current==='lying'||current==='sleep'){wake(true);say('起来啦，继续陪你。');}else run(head?'headpress':'poke');},250);}
  function pointerDown(event){if(event.button!==0||pointer||disposed||paused||!enabled)return;closeMenu();clearTimeout(singleTap);cancelAnimationFrame(inertia);clearTimeout(sleepTimer);const rect=actorButton.getBoundingClientRect();pointer={id:event.pointerId,sx:event.clientX,sy:event.clientY,x:position.x,y:position.y,lastX:event.clientX,lastY:event.clientY,lastTime:performance.now(),vx:0,vy:0,mode:'pending',head:(event.clientY-rect.top)/rect.height<.36};actorButton.setPointerCapture(event.pointerId);}
  function pointerMove(event){if(!pointer||event.pointerId!==pointer.id)return;const dx=event.clientX-pointer.sx,dy=event.clientY-pointer.sy;
    if(pointer.mode==='pending'){pointer.mode=gestureIntent(dx,dy,pointer.head);if(pointer.mode!=='pending'){lastTap=0;beginInteraction();actor.stop();island.classList.add('is-grabbing');}}
    if(pointer.mode==='head'){event.preventDefault();actor.pressHead(clamp(dy/70,0,1));say('轻一点…松手看看。',800);return;}
    if(pointer.mode!=='drag')return;event.preventDefault();const now=performance.now(),dt=Math.max(8,now-pointer.lastTime);pointer.vx=(event.clientX-pointer.lastX)/dt;pointer.vy=(event.clientY-pointer.lastY)/dt;pointer.lastX=event.clientX;pointer.lastY=event.clientY;pointer.lastTime=now;position=constrain({x:pointer.x+dx,y:pointer.y+dy},bounds());body.style.transform=reduced?'':`rotate(${clamp(pointer.vx*7,-11,11)}deg)`;paint();if(now-lastMoveTime>900){say('被你拎起来啦。',1500);lastMoveTime=now;}}
  function settle(vx,vy){let last=performance.now();const tick=now=>{if(disposed||!enabled||paused)return;const dt=Math.min(25,now-last);last=now;const next={x:position.x+vx*dt,y:position.y+vy*dt};const b=bounds(),clamped=constrain(next,b);if(next.x!==clamped.x)vx*=-.25;if(next.y!==clamped.y)vy*=-.25;position=clamped;vx*=Math.pow(.84,dt/16);vy*=Math.pow(.84,dt/16);paint();if(Math.abs(vx)+Math.abs(vy)>.035)inertia=requestAnimationFrame(tick);else{inertia=0;persist();actor.resume();actor.play('hop',{silent:true});say('就在这里陪你。',2300);resetSleep();}};inertia=requestAnimationFrame(tick);}
  function pointerEnd(event,cancelled=false){if(!pointer||event.pointerId!==pointer.id)return;const ended=pointer;pointer=null;island.classList.remove('is-grabbing');body.style.transform='';try{if(actorButton.hasPointerCapture(event.pointerId))actorButton.releasePointerCapture(event.pointerId);}catch{}
    if(cancelled){wake();paint();persist();resetSleep();return;}
    if(ended.mode==='head'){actor.releaseHead({silent:false});say('弹回来啦！',2400);resetSleep();return;}
    if(ended.mode==='drag'){const age=performance.now()-ended.lastTime;const vx=age<100?clamp(ended.vx,-1.7,1.7):0,vy=age<100?clamp(ended.vy,-1.7,1.7):0;if(!reduced&&Math.abs(vx)+Math.abs(vy)>.1)settle(vx,vy);else{persist();actor.resume();actor.play('hop',{silent:true});say('就在这里陪你。',2200);resetSleep();}return;}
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
  function taskReaction(animate=true){
    if(!enabled||paused||disposed||document.hidden)return;
    const q=context.question||'',phase=context.phase;
    const perform=reactionAllowed(animate,phase==='working');
    if(phase==='working'){
      const text=context.message||(/活动|第二课堂|学时|青春/.test(q)?'去青春科大找找活动。':/教室/.test(q)?'看看哪间教室正空着。':/成绩|绩点|学分/.test(q)?'把学业数据整理给你。':/课表|课程安排|上课/.test(q)?'翻翻你的课程安排。':'让我想一想，慢慢说。');
      if(perform)actor.play(context.action||(/活动|教室/.test(q)?'look':'think'),{silent:true});
      say(text,0,true);
    }else if(phase==='error'){
      if(perform)actor.play('confused',{silent:true});
      say(context.message||'没连上。点重试，我再试试。',5000);
    }else if(phase==='done'){
      if(perform)actor.play('celebrate',{silent:true});
      say(context.message||'整理好啦，你慢慢看。',2800);resetSleep();
    }else if(phase==='cancelled'){
      if(perform)actor.wake();
      say('停下啦，等你下一句话。',2600);resetSleep();
    }else{
      if(perform)actor.wake();
      if(context.message)say(context.message,3500);resetSleep();
    }
  }
  function loginReaction(animate=true){
    if(!enabled||paused||disposed||document.hidden)return;
    const login=context.login;
    const messages={intro:'验证完，我在这里接你。',opening:'正在前往学校，稍等一下。',school:'在学校页面完成验证就好。',sync:'把你的校园数据带回来。',welcome:'欢迎回来，今天也一起。',error:'没能连上，我们再试一次。'};
    if(reactionAllowed(animate,['opening','school','sync'].includes(login)))actor.play(login==='welcome'?'celebrate':login==='error'?'confused':'think',{silent:true});
    say(messages[login]||'我在这里等你。',0,true);clearTimeout(sleepTimer);
  }
  function restoreContext(){if(context.login)loginReaction();else taskReaction();}
  function playFeedback(feedback){
    gradeAction=feedback.kind==='grade';
    const action=gradeAction?'laugh':feedback.action||(feedback.kind==='complete'?['celebrate','hop','sway'][completionCount++%3]:feedback.kind==='error'?'confused':'look');
    actor.play(action,{silent:false,automatic:true,...(gradeAction?{replaceAutomatic:true}:{})});
    if(gradeAction)say('少废话你GPA多少',0,true);
    else if(feedback.kind==='question')say(feedback.message||context.message||'收到啦，让我看看。',0,true);
    else say(feedback.message||(feedback.kind==='complete'?'整理好啦，你慢慢看。':feedback.kind==='error'?'这次没接上，我们再试试。':'我也跟过来啦。'),2800);
    resetSleep();
  }
  function feedback(value){
    if(!value||typeof value.id!=='string'||!['question','complete','error','navigate','grade'].includes(value.kind))return;
    const key=`${value.kind}:${value.id}`;
    if(seenFeedback.has(key))return;
    seenFeedback.add(key);if(seenFeedback.size>128)seenFeedback.delete(seenFeedback.values().next().value);
    if(!enabled||paused||disposed||document.hidden||!menu.hidden||context.login)return;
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
  function setContext(next){
    const previous=context;context={...context,...next};overlaid=Boolean(context.login);paint();
    if(!enabled||paused)return;
    // Navigation may update idle context, but it must not truncate the grade laugh or caption.
    // A new business phase/login remains free to take over immediately.
    if(gradeAction){if(!context.login&&previous.phase===context.phase)return;gradeAction=false;}
    if(context.login){loginReaction(previous.login!==context.login);return;}
    if(previous.phase!==context.phase||previous.question!==context.question||previous.view!==context.view||previous.login||previous.message!==context.message){
      taskReaction(previous.phase!==context.phase||Boolean(previous.login));
      if(context.phase==='idle'&&!context.message)say(context.view==='academic'?'课表在这里，有问题就叫我。':context.view==='profile'?'想让我安静点，也可以。':'想问什么？我在这里。',2700);
    }
  }
  function show(){if(enabled)return;enabled=true;onVisibility?.(true);island.hidden=false;layer.dataset.hidden='false';paint();if(paused)return;actor.resume();restoreContext();resetSleep();}
  function hide(){if(!enabled)return;closeMenu();enabled=false;onVisibility?.(false);interrupt();island.hidden=true;bubble.hidden=true;layer.dataset.hidden='true';onAction?.('hidden');}
  function greet(){if(!enabled||paused||disposed||document.hidden)return;run('look');}
  function summon(){show();closeMenu();position={x:bounds().maxX,y:bounds().maxY};paint();persist();if(paused)return;beginInteraction();actor.play('hop',{silent:true});say('来啦，在这儿。',2600);}
  function resize(){cancelAnimationFrame(resizeFrame);resizeFrame=requestAnimationFrame(()=>{if(disposed)return;paint();});}
  function setSound(value){currentSound=Boolean(value);actor.setSound(currentSound);updateMenu();}
  function setReducedMotion(value){if(reduced===Boolean(value))return;if(gradeAction){gradeAction=false;say(bubbleText,2800);}deferredFeedback=null;const restore=deferredReaction;userAction=false;deferredReaction=false;reduced=Boolean(value);cancelAnimationFrame(inertia);actor.setReducedMotion(reduced);body.style.transform='';updateMenu();paint();if(restore)restoreContext();}
  function setPaused(value){if(paused===value)return;paused=value;layer.inert=value;if(value){restoreFocus=null;menu.hidden=true;interrupt();}else if(enabled&&menu.hidden){actor.resume();restoreContext();resetSleep();}}
  const keyboard=event=>{if(event.key==='Escape'){closeMenu();return;}if(event.target!==actorButton)return;const dir={ArrowLeft:[-12,0],ArrowRight:[12,0],ArrowUp:[0,-12],ArrowDown:[0,12]}[event.key];if(dir){event.preventDefault();position={x:position.x+dir[0],y:position.y+dir[1]};paint();persist();return;}if(event.key===' '||event.key==='Enter'){event.preventDefault();run('poke');}};
  const clickMenu=event=>{const action=event.target.closest('[data-pet-action]')?.dataset.petAction;if(action){run(action);return;}const scale=event.target.closest('[data-size]')?.dataset.size;if(scale){size=Number(scale);paint();persist();updateMenu();return;}const command=event.target.closest('[data-pet]')?.dataset.pet;if(command==='motion'){onReducedMotion?.(false);setReducedMotion(false);}if(command==='close')closeMenu();if(command==='hide')hide();if(command==='recall')summon();if(command==='sound'){const next=!currentSound;onSound?.(next);setSound(next);if(next)greet();}};
  const menuKeys=event=>{if(event.key==='Escape'){event.preventDefault();event.stopPropagation();closeMenu();}if(event.key==='Tab'){const nodes=[...menu.querySelectorAll('button')],first=nodes[0],last=nodes.at(-1);if(event.shiftKey&&document.activeElement===first){event.preventDefault();last.focus();}else if(!event.shiftKey&&document.activeElement===last){event.preventDefault();first.focus();}}};
  const outside=event=>{if(!menu.hidden&&!menu.contains(event.target)&&!island.contains(event.target))closeMenu();};
  const contextMenu=event=>{event.preventDefault();openMenu();};
  const visible=()=>{if(document.hidden){interrupt();}else if(enabled&&!paused&&menu.hidden){actor.resume();restoreContext();resetSleep();}};
  actorButton.addEventListener('pointerdown',pointerDown);actorButton.addEventListener('pointermove',pointerMove);actorButton.addEventListener('pointerup',pointerEnd);actorButton.addEventListener('pointercancel',pointerCancel);actorButton.addEventListener('lostpointercapture',pointerCancel);actorButton.addEventListener('contextmenu',contextMenu);actorButton.addEventListener('keydown',keyboard);more.addEventListener('click',openMenu);menu.addEventListener('click',clickMenu);menu.addEventListener('keydown',menuKeys);document.addEventListener('pointermove',followGaze);document.addEventListener('pointerdown',outside);document.addEventListener('visibilitychange',visible);
  const observer=new ResizeObserver(resize);observer.observe(container);
  let observedComposer=null;
  function layout(){const next=visibleNode('.persistent-chat:not([hidden]) .composer');if(next!==observedComposer){if(observedComposer)observer.unobserve(observedComposer);observedComposer=next;if(next)observer.observe(next);}resize();}
  const layoutObserver=new MutationObserver(records=>{if(records.some(record=>!layer.contains(record.target)))layout();});
  layoutObserver.observe(document.body,{childList:true,subtree:true,attributes:true,attributeFilter:['hidden','data-workspace']});layout();
  const b=bounds();position=saved?restoredPoint(saved,b):{x:b.maxX,y:b.maxY};paint();say('可以把我拖到喜欢的位置。',4500);resetSleep();
  return {setContext,feedback,unlockAudio,setSound,setReducedMotion,show,hide,summon,greet,openMenu,closeMenu,setPaused,play:run,say,setBusy:value=>updateBusinessBusy(Boolean(value),userAction),destroy(){if(disposed)return;disposed=true;interrupt();clearTimeout(bubbleTimer);clearTimeout(returnTimer);cancelAnimationFrame(resizeFrame);observer.disconnect();layoutObserver.disconnect();actor.destroy();document.removeEventListener('pointermove',followGaze);document.removeEventListener('pointerdown',outside);document.removeEventListener('visibilitychange',visible);layer.remove();}};
}

// Synthetic preview only. This script never ships with the application.
if (window.parent !== window && window.parent.location.pathname === '/__preview'
  && new URLSearchParams(window.parent.location.search).has('motion')) {
  const output = window.parent.document.createElement('pre');
  output.id = 'motion-report';
  output.style.cssText = 'font:11px/1.6 monospace;max-width:390px;white-space:pre-wrap;margin:0';
  output.textContent = '导航采样：点击底部导航或学业标签后显示本机帧间隔。';
  window.parent.document.querySelector('#motion-report')?.remove();
  window.parent.document.body.append(output);
  const records = [];
  let sequence = 0;
  const benchmark = window.parent.document.createElement('button');
  benchmark.id = 'motion-benchmark';
  benchmark.textContent = '连续采样主导航（约 7 秒）';
  window.parent.document.querySelector('#motion-benchmark')?.remove();
  output.before(benchmark);
  benchmark.addEventListener('click', async () => {
    benchmark.disabled = true;
    benchmark.dataset.complete = 'false';
    records.length = 0;
    // Let the automation click finish before sampling. Subsequent navigation is
    // driven by this preview harness, without repeated accessibility snapshots.
    await new Promise(resolve => setTimeout(resolve, 500));
    for (const label of ['服务', '学业', '活动', '我的', '问答', '学业']) {
      [...document.querySelectorAll('.scaffold-tab-bar button')]
        .find(button => button.textContent.trim() === label)?.click();
      await new Promise(resolve => setTimeout(resolve, 1000));
    }
    benchmark.dataset.complete = 'true';
    benchmark.disabled = false;
  });
  const longTasks = [];
  if (PerformanceObserver.supportedEntryTypes.includes('longtask')) {
    new PerformanceObserver(list => longTasks.push(...list.getEntries()))
      .observe({ type:'longtask', buffered:false });
  }
  document.addEventListener('click', event => {
    const button = event.target.closest?.('.scaffold-tab-bar button, .scaffold-rail-links button, [role="tab"]');
    if (!button) return;
    const id = ++sequence;
    const label = button.textContent.trim();
    const start = performance.now();
    const gaps = [];
    let previous;
    let snapshotSeen = false;
    function sample(now) {
      if (id !== sequence) return;
      if (previous !== undefined) gaps.push(now - previous);
      previous = now;
      snapshotSeen ||= document.getAnimations().some(animation =>
        animation.effect?.pseudoElement?.startsWith('::view-transition'));
      if (now - start < 750) { requestAnimationFrame(sample); return; }
      const sorted = [...gaps].sort((a,b) => a-b);
      records.push({ label, maxGapMs:+Math.max(0,...gaps).toFixed(1),
        p95GapMs:+(sorted[Math.floor(sorted.length*.95)] || 0).toFixed(1),
        gapsOver33ms:gaps.filter(value=>value>33.4).length,
        longTasks:longTasks.filter(task=>task.startTime>=start&&task.startTime<now).length,
        snapshotSeen });
      output.textContent = '本机预览导航采样（不代表手机帧率）\n' + JSON.stringify(records.slice(-12), null, 2);
      output.dataset.sample = String(id);
    }
    requestAnimationFrame(sample);
  }, true);
}

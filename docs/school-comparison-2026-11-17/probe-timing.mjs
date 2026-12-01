// Run from the repository: node docs/school-comparison-2026-11-17/probe-timing.mjs /path/to/MyUSTC
// Runs the unmodified source scripts in synthetic DOMs. No network or real credentials.
import { readFileSync } from 'node:fs';
import { createRequire } from 'node:module';
import { resolve } from 'node:path';
const require = createRequire(resolve('frontend/package.json'));
const { JSDOM } = require('jsdom');
const reference = readFileSync(resolve(process.argv[2], 'app/src/main/java/com/feixu/myustc/Browser.kt'), 'utf8');
const method = reference.split('private fun fillPasswordAwait()')[1].split('private fun fillEmailPassword()')[0];
const referenceScript = method.split('"""')[1].replaceAll('$username', 'SYNTHETIC').replaceAll('$password', 'SYNTHETIC_ONLY');
const localScript = readFileSync('mobile/android/app/src/main/res/raw/school_autofill.js', 'utf8');
const form = '<form id="normalLoginForm" action="login"><input id="nameInput" name="username"><input type="password"><button id="submitBtn" type="button">Login</button></form>';
const pause = ms => new Promise(resolve => setTimeout(resolve, ms));
const results = [];
for (const application of ['MyUSTC', 'Xiaowo']) {
  for (const scenario of ['form already present', 'form inserted later', 'disabled submit']) {
    const dom = new JSDOM('<!doctype html><html><body></body></html>', { url: 'https://id.ustc.edu.cn/cas/login', runScripts: 'outside-only' });
    const w = dom.window;
    w.HTMLElement.prototype.getClientRects = function () { return [new w.DOMRect(0, 0, 100, 30)]; };
    let clicks = 0, fillOffers = 0, receive;
    const insert = () => {
      w.document.body.innerHTML = form;
      const button = w.document.getElementById('submitBtn');
      if (scenario === 'disabled submit') button.disabled = true;
      button.addEventListener('click', () => clicks++);
    };
    w.xiaowoSchoolLogin = {
      addEventListener: (_, fn) => { receive = fn; }, removeEventListener() {},
      postMessage(value) {
        const message = JSON.parse(value);
        if (message.kind === 'ready') {
          fillOffers++;
          receive({ data: JSON.stringify({ nonce: 'fixture', kind: 'fill', username: 'SYNTHETIC', password: 'SYNTHETIC_ONLY', submit: true }) });
        }
      },
    };
    if (scenario !== 'form inserted later') insert();
    w.eval(application === 'MyUSTC' ? referenceScript : `${localScript}('fixture', true);`);
    if (scenario === 'form inserted later') insert();
    await pause(100);
    const state = () => ({ filled: w.document.getElementById('nameInput').value === 'SYNTHETIC' && w.document.querySelector('input[type=password]').value === 'SYNTHETIC_ONLY', clicks });
    const beforeExtraMutation = state();
    w.document.body.appendChild(w.document.createElement('span'));
    await pause(100);
    results.push({ application, scenario, beforeExtraMutation, afterExtraMutation: state(), ...(application === 'Xiaowo' ? { fillOffers } : {}) });
    w.obs?.disconnect();
    w.obsTab?.disconnect();
    w.__xiaowoSchoolAutofill?.dispose();
    w.close();
  }
}
console.log(JSON.stringify({ environment: 'jsdom synthetic DOM; callback installation simulated; not an Android or school-login timing benchmark', results }, null, 2));

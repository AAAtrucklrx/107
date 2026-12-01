(function (nonce, initiallyRemember) {
  'use strict';
  const trusted = () => window.top === window && location.origin === 'https://id.ustc.edu.cn'
    && location.pathname === '/cas/login' && !location.hash;
  const bridge = window.xiaowoSchoolLogin;
  if (!trusted() || !bridge) return;
  const previous = window.__xiaowoSchoolAutofill;
  if (previous && previous.nonce === nonce) return true;
  if (previous) previous.dispose();
  let remember = initiallyRemember, disposed = false, offered = false, filled = false, blocked = false;
  let revoked = false, submitCaptured = false, reportedError = null;
  let pendingSubmit = null;
  const trustedDevices = new WeakSet();
  const visible = (element) => !!element && element.getClientRects().length > 0
    && getComputedStyle(element).visibility !== 'hidden' && getComputedStyle(element).display !== 'none';
  const send = (kind, data = {}) => {
    if (!disposed && trusted()) bridge.postMessage(JSON.stringify({ ...data, kind, nonce }));
  };
  const secondaryVerification = () => document.getElementById('login-rule-type')?.textContent.trim() === 'group';
  const fields = () => {
    // The school's second verification keeps the known username hidden in this form.
    const knownAccounts = secondaryVerification()
      ? document.querySelectorAll('form#normalLoginForm input[name="username"][autocomplete="username"]') : [];
    const knownAccount = knownAccounts.length === 1 ? knownAccounts[0] : null;
    const username = document.getElementById('nameInput') || document.querySelector('input#username[name="username"]') || knownAccount;
    // The school's eye control reveals this same field by changing its type to text.
    const button = document.getElementById('submitBtn') || document.querySelector('form#fm1 button[type="submit"], form#fm1 input[type="submit"]');
    if (!username || username.tagName !== 'INPUT' || (!visible(username) && username !== knownAccount) || username.disabled) return null;
    const form = username.form;
    const passwords = Array.from(document.querySelectorAll('input[type="password"], form#normalLoginForm .passwordInput input[type="text"][autocomplete="new-password"]'))
      .filter(el => el.form === form && visible(el) && !el.disabled);
    if (passwords.length !== 1 || (button?.form && button.form !== form)) return null;
    if (form) {
      const action = new URL(form.action || location.href, location.href);
      if (action.origin !== 'https://id.ustc.edu.cn' || action.username || action.password || (form.target && form.target !== '_self')) return null;
    }
    return { username, password: passwords[0], button };
  };
  const schoolError = () => {
    const message = document.getElementById('login-error-msg')?.textContent.trim() || '';
    const alerts = Array.from(document.querySelectorAll('.ant-form-item-explain-error,.ant-message-error,.ant-alert-error'))
      .filter(visible).map(el => el.textContent.trim()).filter(Boolean);
    const casAlerts = Array.from(document.querySelectorAll('.ant-alert-message')).filter(visible).map(el => el.textContent.trim());
    const text = [message, ...alerts, ...casAlerts].join(' ');
    if (/(?:账号|用户名|密码).{0,18}(?:错误|不正确|不匹配|无效)|invalid (?:user(?:name)?|password|credentials)|incorrect password/i.test(text)) return 'error';
    if (/验证码|短信验证|滑块|人机验证|captcha|verification code/i.test(text)) return 'interaction';
    const code = document.getElementById('login-error-code')?.textContent.trim();
    return message || alerts.length || (code && code !== '0') ? 'transient' : null;
  };
  const needsInteraction = () => {
    if (secondaryVerification()) return true;
    if (Array.from(document.querySelectorAll('input')).some(el => visible(el)
      && /captcha|verify|verification|sms|otp|验证码|短信/i.test([el.id, el.name, el.placeholder, el.autocomplete].join(' ')))) return true;
    return Array.from(document.querySelectorAll('iframe,[role="dialog"],.ant-modal,.geetest_panel,.yidun_popup'))
      .some(el => visible(el) && /captcha|verify|验证码|安全验证|滑块|短信验证|人机验证/i.test([el.id, el.className, el.getAttribute('src'), el.textContent].join(' ')));
  };
  const trustDevice = () => {
    if (!remember || revoked) return;
    for (const checkbox of document.querySelectorAll('input.ant-checkbox-input[type="checkbox"]')) {
      const label = Array.from(checkbox.labels || []).map(el => el.textContent).join(' ');
      if (checkbox.disabled || checkbox.checked || trustedDevices.has(checkbox) || !visible(checkbox)
        || !/信任.{0,5}设备|记住.{0,5}设备|trust (?:this )?device/i.test(label)) continue;
      trustedDevices.add(checkbox);
      checkbox.click();
    }
  };
  const capture = () => {
    if (!remember || disposed || !trusted() || submitCaptured) return;
    const value = fields();
    if (value) {
      submitCaptured = true;send('capture', { username: value.username.value, password: value.password.value });
      setTimeout(inspect, 0);
    }
  };
  const inspect = () => {
    if (disposed || !trusted()) return;
    trustDevice();
    const error = schoolError();
    if (error) {
      pendingSubmit = null;
      if (reportedError !== error || submitCaptured) {
        reportedError = error; blocked = true; offered = true; submitCaptured = false; send(error);
      }
      return;
    }
    reportedError = null;
    if (needsInteraction()) {
      pendingSubmit = null;
      if (!blocked) { blocked = true; offered = true; send('interaction'); }
      return;
    }
    if (!offered && fields()) { offered = true; send('ready'); }
    if (!pendingSubmit || blocked || !remember || revoked) return;
    const value = fields();
    if (!value || value.username !== pendingSubmit.username || value.password !== pendingSubmit.password
      || value.username.value !== pendingSubmit.usernameValue || value.password.value !== pendingSubmit.passwordValue) {
      pendingSubmit = null; blocked = true; send('transient'); return;
    }
    const button = value.button;
    if (!visible(button) || button.disabled || button.getAttribute('aria-disabled') === 'true') return;
    const action = new URL(button.getAttribute('formaction') || value.username.form?.action || location.href, location.href);
    if (action.origin !== location.origin || action.username || action.password
      || (button.formTarget && button.formTarget !== '_self')) {
      pendingSubmit = null; blocked = true; send('transient'); return;
    }
    // Reserve before click: the school's handler may synchronously mutate or navigate.
    pendingSubmit = null;
    capture(); send('submitted'); button.click();
  };
  const receive = (event) => {
    if (disposed || !trusted()) return;
    let data;
    try { data = JSON.parse(event.data); } catch (_) { return; }
    if (data.nonce !== nonce || data.kind !== 'fill' || filled || !remember || revoked) return;
    if (blocked || schoolError() || needsInteraction()) { inspect(); return; }
    const value = fields();
    if (!value) { send('transient'); return; }
    filled = true;
    const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set;
    setter.call(value.username, data.username);
    value.username.dispatchEvent(new Event('input', { bubbles: true }));
    setter.call(value.password, data.password);
    value.password.dispatchEvent(new Event('input', { bubbles: true }));
    send('filled');
    // Filling and submitting are different readiness stages. Only the school's
    // normal button handler may submit; wait for it without refilling the fields.
    if (data.submit) {
      pendingSubmit = { username: value.username, password: value.password,
        usernameValue: data.username, passwordValue: data.password };
      inspect();
    }
  };
  bridge.addEventListener('message', receive);
  const onInput = (event) => {
    const value = fields();
    if (event.isTrusted && value && (event.target === value.username || event.target === value.password)) {
      submitCaptured = false;
      if (pendingSubmit || !filled) { pendingSubmit = null; filled = true; offered = true; blocked = true; send('interaction'); }
    }
  };
  const onSubmit = (event) => {
    const value = fields();
    if (!value) return;
    if ((event.type === 'submit' && event.target === value.username.form)
      || (event.type === 'click' && value.button && (event.target === value.button || value.button.contains(event.target)))) {
      // A real/manual submission owns the form now, including a native fill reply
      // still in transit. It must never overwrite the user's values or click again.
      filled = true; offered = true; pendingSubmit = null; capture();
    }
  };
  document.addEventListener('input', onInput, true);
  document.addEventListener('change', onInput, true);
  document.addEventListener('submit', onSubmit, true);
  document.addEventListener('click', onSubmit, true);
  const observer = new MutationObserver(inspect);
  observer.observe(document, { childList: true, subtree: true, attributes: true, characterData: true });
  window.__xiaowoSchoolAutofill = {
    nonce,
    remember(enabled) { remember = !!enabled; if (!remember) {revoked = true;offered = true;pendingSubmit = null;} else inspect(); },
    dispose() {
      disposed = true; pendingSubmit = null; observer.disconnect();
      bridge.removeEventListener('message', receive);
      document.removeEventListener('input', onInput, true);
      document.removeEventListener('change', onInput, true);
      document.removeEventListener('submit', onSubmit, true);
      document.removeEventListener('click', onSubmit, true);
    }
  };
  inspect();
  return true;
})

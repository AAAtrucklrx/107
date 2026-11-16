(function (nonce, initiallyRemember) {
  'use strict';
  const trusted = () => window.top === window && location.origin === 'https://id.ustc.edu.cn'
    && location.pathname === '/cas/login' && !location.hash;
  const bridge = window.xiaowoSchoolLogin;
  if (!trusted() || !bridge) return;
  const previous = window.__xiaowoSchoolAutofill;
  if (previous && previous.nonce === nonce) return;
  if (previous) previous.dispose();
  let remember = initiallyRemember, disposed = false, offered = false, filled = false, blocked = false;
  let revoked = false, submitCaptured = false, hadError = false;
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
    const passwords = Array.from(document.querySelectorAll('input[type="password"], form#normalLoginForm .passwordInput input[type="text"][autocomplete="new-password"]')).filter(visible);
    const button = document.getElementById('submitBtn') || document.querySelector('form#fm1 button[type="submit"], form#fm1 input[type="submit"]');
    if (!username || username.tagName !== 'INPUT' || (!visible(username) && username !== knownAccount) || username.disabled
      || passwords.length !== 1 || passwords[0].disabled || !visible(button) || button.disabled) return null;
    const form = username.form;
    if (form && (passwords[0].form !== form || (button.form && button.form !== form))) return null;
    if (form) {
      const action = new URL(form.action || location.href, location.href);
      if (action.origin !== 'https://id.ustc.edu.cn' || action.username || action.password || (form.target && form.target !== '_self')) return null;
    }
    return { username, password: passwords[0], button };
  };
  const hasError = () => {
    const code = document.getElementById('login-error-code');
    const message = document.getElementById('login-error-msg');
    if ((code && code.textContent.trim() && code.textContent.trim() !== '0') || (message && message.textContent.trim())) return true;
    return Array.from(document.querySelectorAll('.ant-form-item-explain-error,.ant-message-error,.ant-alert-error,[role="alert"]'))
      .some(el => visible(el) && el.textContent.trim());
  };
  const needsInteraction = () => {
    if (secondaryVerification()) return true;
    if (Array.from(document.querySelectorAll('input')).some(el => visible(el)
      && /captcha|verify|verification|sms|otp|验证码|短信/i.test([el.id, el.name, el.placeholder, el.autocomplete].join(' ')))) return true;
    return Array.from(document.querySelectorAll('iframe,[role="dialog"],.ant-modal,.geetest_panel,.yidun_popup'))
      .some(el => visible(el) && /captcha|verify|验证码|安全验证|滑块|短信验证|人机验证/i.test([el.id, el.className, el.getAttribute('src'), el.textContent].join(' ')));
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
    if (hasError()) {
      if (!hadError || submitCaptured) { hadError = true; blocked = true; offered = true; submitCaptured = false; send('error'); }
      return;
    }
    hadError = false;
    if (needsInteraction()) {
      if (!blocked) { blocked = true; offered = true; send('interaction'); }
      return;
    }
    if (!offered && fields()) { offered = true; send('ready'); }
  };
  const receive = (event) => {
    if (disposed || !trusted()) return;
    let data;
    try { data = JSON.parse(event.data); } catch (_) { return; }
    if (data.nonce !== nonce || data.kind !== 'fill' || filled || !remember || revoked) return;
    if (secondaryVerification()) { send('interaction'); return; }
    const value = fields();
    if (!value) { send('interaction'); return; }
    filled = true;
    const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set;
    setter.call(value.username, data.username);
    value.username.dispatchEvent(new Event('input', { bubbles: true }));
    setter.call(value.password, data.password);
    value.password.dispatchEvent(new Event('input', { bubbles: true }));
    // Use the school's normal click handler; it owns encryption and challenge rules.
    if (data.submit && !blocked && !hasError() && !needsInteraction() && !value.button.disabled) {
      capture();send('submitted'); value.button.click();
    } else send('interaction');
  };
  bridge.addEventListener('message', receive);
  const onInput = (event) => { if (event.isTrusted) submitCaptured = false; };
  const onSubmit = (event) => {
    const value = fields();
    if (!value) return;
    if (event.type === 'submit' && event.target === value.username.form) capture();
    if (event.type === 'click' && (event.target === value.button || value.button.contains(event.target))) capture();
  };
  document.addEventListener('input', onInput, true);
  document.addEventListener('change', onInput, true);
  document.addEventListener('submit', onSubmit, true);
  document.addEventListener('click', onSubmit, true);
  const observer = new MutationObserver(inspect);
  observer.observe(document.documentElement, { childList: true, subtree: true, attributes: true });
  const timer = setTimeout(() => { if (!offered && !disposed) send('interaction'); }, 12000);
  window.__xiaowoSchoolAutofill = {
    nonce,
    remember(enabled) { remember = !!enabled; if (!remember) {revoked = true;offered = true;} },
    dispose() {
      disposed = true; observer.disconnect(); clearTimeout(timer);
      bridge.removeEventListener('message', receive);
      document.removeEventListener('input', onInput, true);
      document.removeEventListener('change', onInput, true);
      document.removeEventListener('submit', onSubmit, true);
      document.removeEventListener('click', onSubmit, true);
    }
  };
  inspect();
})

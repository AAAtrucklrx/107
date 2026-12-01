/** @vitest-environment-options {"url":"https://id.ustc.edu.cn/cas/login"} */
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";

const script = readFileSync(resolve("../mobile/android/app/src/main/res/raw/school_autofill.js"), "utf8");

type BridgeMessage = { kind: string; username?: string; password?: string };
type SchoolWindow = Window & {
  xiaowoSchoolLogin?: {
    postMessage: (payload: string) => void;
    addEventListener: (kind: string, listener: (event: { data: string }) => void) => void;
    removeEventListener: (kind: string, listener: (event: { data: string }) => void) => void;
  };
  __xiaowoSchoolAutofill?: { dispose: () => void };
};
const schoolWindow = window as SchoolWindow;
let messages: BridgeMessage[];
const replies = new Set<(event: { data: string }) => void>();

// Structural fixture from the public mobile CAS bundle on 2026-11-11:
// /gate/public/cas-login/main-es2015.f838722b1367ea6104e3.js
// The visible password input has no id/name; the eye control changes its type.
const form = `<form id="normalLoginForm" method="POST" action="login" autocomplete="off">
  <input id="nameInput" name="username" autocomplete="username">
  <div class="login-normal-item passwordInput"><nz-input-group>
    <input type="password" autocomplete="new-password" maxlength="200">
    <div class="eyes-icon" role="button" aria-label="显示密码"></div>
  </nz-input-group></div>
  <button id="submitBtn"><span>登录</span></button>
</form>`;

// The school's authenticationType === "group" branch renders the same password
// and submit button, but replaces #nameInput with this CSS-hidden username.
function useKnownAccount() {
  const account = username();
  account.removeAttribute("id");
  account.style.display = "none";
  const branch = document.createElement("span");
  branch.id = "login-rule-type";
  branch.hidden = true;
  branch.textContent = "group";
  document.body.prepend(branch);
}

beforeEach(() => {
  messages = [];
  replies.clear();
  document.body.innerHTML = form;
  vi.spyOn(HTMLElement.prototype, "getClientRects").mockImplementation(function (this: HTMLElement) {
    // jsdom has no layout. Keep the production visibility check meaningful for hidden fixtures.
    return (this.closest("[hidden]") ? [] : [new DOMRect(0, 0, 100, 30)]) as unknown as DOMRectList;
  });
  schoolWindow.xiaowoSchoolLogin = {
    postMessage: payload => { messages.push(JSON.parse(payload)); },
    addEventListener: (_kind, listener) => { replies.add(listener); },
    removeEventListener: (_kind, listener) => { replies.delete(listener); },
  };
  document.querySelector<HTMLFormElement>("form")!.addEventListener("submit", event => event.preventDefault());
  username().value = "SYNTHETIC_A";
  password().value = "SYNTHETIC_PASSWORD_ONLY";
  document.querySelector(".eyes-icon")!.addEventListener("click", () => {
    password().type = password().type === "password" ? "text" : "password";
  });
});

afterEach(() => {
  schoolWindow.__xiaowoSchoolAutofill?.dispose();
  delete schoolWindow.__xiaowoSchoolAutofill;
  delete schoolWindow.xiaowoSchoolLogin;
  document.body.innerHTML = "";
  vi.restoreAllMocks();
});

function username() { return document.getElementById("nameInput") as HTMLInputElement; }
function password() { return document.querySelector<HTMLInputElement>(".passwordInput input")!; }
function install(remember = true) { window.eval(`${script}("synthetic-document", ${remember});`); }
function submit(method: "button" | "enter") {
  if (method === "button") document.querySelector<HTMLButtonElement>("#submitBtn")!.click();
  else document.querySelector<HTMLFormElement>("#normalLoginForm")!.requestSubmit();
}
function captures() { return messages.filter(message => message.kind === "capture"); }

function fill(submit = true) {
  for (const listener of replies) listener({ data: JSON.stringify({ kind: "fill", nonce: "synthetic-document",
    username: "SYNTHETIC_SAVED", password: "SYNTHETIC_SAVED_PASSWORD", submit }) });
}

test.each(['disabled', 'absent'])("fills before the %s submit button becomes usable, then submits once", async state => {
  const button = document.querySelector<HTMLButtonElement>('#submitBtn')!;
  const clicked = vi.fn(); button.addEventListener('click', clicked);
  if (state === 'disabled') button.disabled = true; else button.remove();
  install();
  expect(messages.some(message => message.kind === 'ready')).toBe(true);
  fill();
  expect(username().value).toBe('SYNTHETIC_SAVED');
  expect(password().value).toBe('SYNTHETIC_SAVED_PASSWORD');
  expect(clicked).not.toHaveBeenCalled();
  expect(messages.some(message => message.kind === 'submitted')).toBe(false);
  button.disabled = false; document.querySelector('form')!.append(button);
  await vi.waitFor(() => expect(clicked).toHaveBeenCalledOnce());
  button.disabled = true; button.disabled = false; fill();
  await Promise.resolve();
  expect(clicked).toHaveBeenCalledOnce();
  expect(captures()).toHaveLength(1);
});

test.each(['captcha', 'error', 'changed fields', 'replaced form', 'revoked'])("stops a pending automatic submit after %s", async change => {
  const button = document.querySelector<HTMLButtonElement>('#submitBtn')!;
  button.disabled = true;
  const clicked = vi.fn(); button.addEventListener('click', clicked);
  install(); fill();
  expect(username().value).toBe('SYNTHETIC_SAVED');
  if (change === 'captcha') document.body.insertAdjacentHTML('beforeend', '<input id="captcha">');
  if (change === 'error') document.body.insertAdjacentHTML('beforeend', '<div id="login-error-msg">密码错误</div>');
  if (change === 'changed fields') password().value = 'MANUAL_EDIT';
  if (change === 'replaced form') document.body.innerHTML = form;
  if (change === 'revoked') window.eval('window.__xiaowoSchoolAutofill.remember(false)');
  button.disabled = false;
  await Promise.resolve();
  expect(clicked).not.toHaveBeenCalled();
  expect(messages.some(message => message.kind === 'submitted')).toBe(false);
});

test('repeated installation cannot repeat a saved-password submission', () => {
  const clicked = vi.fn(); document.querySelector('#submitBtn')!.addEventListener('click', clicked);
  install(); fill(); install(); fill();
  expect(clicked).toHaveBeenCalledOnce();
});

test('a delayed fill reply cannot overwrite or resubmit an early manual submission', () => {
  const clicked = vi.fn(); document.querySelector('#submitBtn')!.addEventListener('click', clicked);
  install(); submit('button'); fill();
  expect(username().value).toBe('SYNTHETIC_A');
  expect(clicked).toHaveBeenCalledOnce();
  expect(captures()).toHaveLength(1);
});

test.each(["button", "enter"] as const)("captures a masked school password on %s submission", method => {
  install();
  submit(method);
  expect(captures()).toEqual([expect.objectContaining({ username: "SYNTHETIC_A", password: "SYNTHETIC_PASSWORD_ONLY" })]);
});

test("captures before the school's risk handler prevents the default button submission", () => {
  document.querySelector("#submitBtn")!.addEventListener("click", event => event.preventDefault());
  install();
  submit("button");
  expect(captures()).toEqual([expect.objectContaining({ username: "SYNTHETIC_A", password: "SYNTHETIC_PASSWORD_ONLY" })]);
});

test("captures when Angular creates the masked form after script installation", () => {
  document.body.innerHTML = "";
  install();
  document.body.innerHTML = form;
  username().value = "SYNTHETIC_A";
  password().value = "SYNTHETIC_PASSWORD_ONLY";
  document.querySelector("form")!.addEventListener("submit", event => event.preventDefault());
  submit("button");
  expect(captures()).toEqual([expect.objectContaining({ username: "SYNTHETIC_A", password: "SYNTHETIC_PASSWORD_ONLY" })]);
});

test.each(["button", "enter"] as const)("captures the same school password after its eye control reveals it on %s submission", method => {
  install();
  document.querySelector<HTMLElement>(".eyes-icon")!.click();
  expect(password().type).toBe("text");
  submit(method);
  expect(captures()).toEqual([expect.objectContaining({ username: "SYNTHETIC_A", password: "SYNTHETIC_PASSWORD_ONLY" })]);
});

test.each(["button", "enter"] as const)("captures a masked password with the school's known username in the same form on %s submission", method => {
  useKnownAccount();
  install();
  submit(method);
  expect(captures()).toEqual([expect.objectContaining({ username: "SYNTHETIC_A", password: "SYNTHETIC_PASSWORD_ONLY" })]);
});

test("does not capture the known-account form without consent", () => {
  useKnownAccount();
  install(false);
  submit("button");
  expect(captures()).toEqual([]);
});

test("leaves the school's second verification to the user instead of requesting automatic fill", () => {
  useKnownAccount();
  install();
  expect(messages.some(message => message.kind === "interaction")).toBe(true);
  expect(messages.some(message => message.kind === "ready")).toBe(false);
});

test("a pending fill cannot change fields after the school switches to second verification", () => {
  install();
  expect(messages.some(message => message.kind === "ready")).toBe(true);
  useKnownAccount();
  for (const listener of replies) listener({ data: JSON.stringify({ kind: "fill", nonce: "synthetic-document",
    username: "SYNTHETIC_QUEUED", password: "SYNTHETIC_QUEUED_PASSWORD", submit: true }) });
  expect(document.querySelector<HTMLInputElement>('input[name="username"]')!.value).toBe("SYNTHETIC_A");
  expect(password().value).toBe("SYNTHETIC_PASSWORD_ONLY");
  expect(captures()).toEqual([]);
});

test("does not accept an ambiguous username in the known-account form", () => {
  useKnownAccount();
  document.querySelector("form")!.append(document.querySelector('input[name="username"]')!.cloneNode());
  install();
  submit("button");
  expect(captures()).toEqual([]);
});

test("does not borrow a hidden username from another form", () => {
  useKnownAccount();
  const account = document.querySelector<HTMLInputElement>('input[name="username"]')!;
  const unrelated = document.createElement("form");
  unrelated.id = "unrelated";
  unrelated.append(account);
  document.body.prepend(unrelated);
  install();
  submit("button");
  expect(captures()).toEqual([]);
});

test.each(["password", "text"])("does not capture a %s password without consent", type => {
  password().type = type;
  install(false);
  submit("button");
  expect(captures()).toEqual([]);
});

test("does not treat unrelated visible text as a revealed password", () => {
  password().remove();
  const ordinary = document.createElement("input");
  ordinary.type = "text";
  ordinary.name = "department";
  ordinary.value = "SYNTHETIC_DEPARTMENT";
  document.querySelector("form")!.prepend(ordinary);
  install();
  submit("button");
  expect(captures()).toEqual([]);
});

test("ignores a hidden password input from an unrelated form", () => {
  const unrelated = document.createElement("form");
  unrelated.hidden = true;
  unrelated.innerHTML = '<input type="password" value="SYNTHETIC_UNRELATED_ONLY">';
  document.body.prepend(unrelated);
  install();
  submit("button");
  expect(captures()).toEqual([expect.objectContaining({ password: "SYNTHETIC_PASSWORD_ONLY" })]);
});


test("waits for a late CAS form rather than reporting human verification at twelve seconds", async () => {
  vi.useFakeTimers();
  try {
    document.body.replaceChildren();
    install();
    await vi.advanceTimersByTimeAsync(13_000);
    expect(messages).toEqual([]);
    document.body.innerHTML = form;
    await Promise.resolve();
    expect(messages.map(message => message.kind)).toEqual(["ready"]);
  } finally { vi.useRealTimers(); }
});

test("checks only the visible trust-device box with local consent", async () => {
  document.body.insertAdjacentHTML("beforeend", `
    <label><input class="ant-checkbox-input" type="checkbox">其他选项</label>
    <label><input id="trust-device" class="ant-checkbox-input" type="checkbox">信任此设备</label>`);
  install();
  expect(document.querySelector<HTMLInputElement>("#trust-device")!.checked).toBe(true);
  expect(document.querySelector<HTMLInputElement>(".ant-checkbox-input")!.checked).toBe(false);
});

test("an unrelated information alert does not prevent autofill", () => {
  document.body.insertAdjacentHTML("beforeend", '<div role="alert">系统通知</div>');
  install();
  expect(messages.map(message => message.kind)).toEqual(["ready"]);
});

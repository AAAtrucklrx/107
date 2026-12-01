import { act, fireEvent, render, screen } from '@testing-library/react';
import { useState, type ReactNode } from 'react';
import { beforeEach, expect, test, vi } from 'vitest';
import type { SessionPayload } from './types';
type SessionState = ReturnType<typeof import('./session/SessionProvider').useSession>;
const fixture = vi.hoisted(() => ({ current: {} as SessionState }));
vi.mock('./session/SessionProvider', () => ({
  SessionProvider: ({ children }: { children: ReactNode }) => children,
  useSession: () => fixture.current,
}));
vi.mock('./mascot/MascotLayer', () => ({ MascotLayer: () => null }));
vi.mock('./workspaces/ProfileWorkspace', () => ({ ProfileWorkspace: () => null }));
vi.mock('./workspaces/CampusWorkspace', () => ({ CampusWorkspace: () => null }));
vi.mock('./workspaces/ChatWorkspace', () => ({ ChatWorkspace: () => {
  const [draft, setDraft] = useState('未发送的聊天草稿');
  return <><p>已缓存的聊天消息</p><textarea aria-label="聊天草稿" value={draft} onChange={e => setDraft(e.target.value)} /></>;
} }));
vi.mock('./workspaces/AcademicWorkspace', () => ({ AcademicWorkspace: () => {
  const [filter, setFilter] = useState('');
  return <><p>已缓存的成绩数据</p><input aria-label="学业筛选" value={filter} onChange={e => setFilter(e.target.value)} /></>;
} }));
import { App } from './App';
const session: SessionPayload = {
  session_version: 2, csrf_token: '', jw_session: false,
  principal: { id: 'SYNTHETIC_A', authenticated: true, auth_mode: 'cas', is_admin: false, review_namespace: null,
    profile: { id: 'SYNTHETIC_A', name: '测试同学', major: '', grade: '' } },
  capabilities: { public_chat: true, server_history: true, personal_academic: true, knowledge_review: false, production_publish: false },
  connections: { jw: { status: 'reconnect_required', checked_at: 1 }, young: { status: 'unknown', checked_at: null } },
};
beforeEach(() => {
  window.history.replaceState({}, '', '/academic');
  fixture.current = {
    session, mobile: true, mobileState: { phase: 'ready', session }, offline: false, error: null, busy: false,
    config: { environment: 'production', auth_mode: 'cas', version: 'test', features: { chat: true, web_search: false, personal_workspace: true, review_workspace: false, ingestion_worker: false }, time_budget_seconds: { total: 1, search: 0, evidence: 0, generation: 1 } },
    theme: 'light', toggleTheme: vi.fn(), loginOpen: false, openLogin: vi.fn(), closeLogin: vi.fn(), reload: vi.fn(async () => {}),
    demoLogin: vi.fn(async () => false), logout: vi.fn(async () => true), demoReset: vi.fn(async () => false), demoResetVersion: 0,
    startSchoolLogin: vi.fn(), enterAnonymous: vi.fn(), retryMobile: vi.fn(), disableAutomaticLogin: vi.fn(async () => {}),
  };
});
test('silent recovery and success retain route, chat draft, messages and current page state', async () => {
  window.history.replaceState({}, '', '/');
  const view = render(<App />);
  const chat = screen.getByLabelText('聊天草稿');
  act(() => { window.history.pushState({}, '', '/academic'); window.dispatchEvent(new PopStateEvent('popstate')); });
  const filter = await screen.findByLabelText('学业筛选'); fireEvent.change(filter, { target: { value: '图论' } });
  fixture.current.mobileState = { phase: 'ready', session, verifying: true }; view.rerender(<App />);
  expect(screen.getByText('正在恢复学校连接，本机数据可继续查看。')).toBeInTheDocument();
  expect(window.location.pathname).toBe('/academic'); expect(filter).toHaveValue('图论');
  expect(screen.getByLabelText('聊天草稿')).toBe(chat); expect(chat).toHaveValue('未发送的聊天草稿');
  expect(screen.getByText('已缓存的聊天消息')).toBeInTheDocument(); expect(screen.getByText('已缓存的成绩数据')).toBeInTheDocument();
  const connected = { ...session, jw_session: true };
  fixture.current.session = connected; fixture.current.mobileState = { phase: 'ready', session: connected }; view.rerender(<App />);
  expect(screen.queryByText('正在恢复学校连接，本机数据可继续查看。')).not.toBeInTheDocument();
  expect(window.location.pathname).toBe('/academic'); expect(screen.getByLabelText('学业筛选')).toBe(filter); expect(filter).toHaveValue('图论');
  expect(screen.getByLabelText('聊天草稿')).toBe(chat);
});
test('stopped automatic submission offers manual school verification', () => {
  fixture.current.mobileState = { phase: 'ready', session, schoolSyncUnavailable: true, schoolRecoveryStopped: true,
    error: '无法确认本次学校登录结果，已停止自动提交；请手动连接或检查网络。' };
  render(<App />);
  expect(screen.getByText(/无法确认本次学校登录结果/)).toBeInTheDocument();
  fireEvent.click(screen.getByRole('button', { name: '学校验证' }));
  expect(fixture.current.openLogin).toHaveBeenCalledOnce(); expect(fixture.current.reload).not.toHaveBeenCalled();
});
test('manual connection guidance appears once when auto login is unavailable', () => {
  const message = '未开启自动登录或未保存有效凭据，请手动连接学校账号。';
  fixture.current.error = message;
  fixture.current.mobileState = { phase: 'ready', session, schoolRecoveryStopped: true, error: message };
  render(<App />);
  expect(screen.getAllByText(message)).toHaveLength(1);
});

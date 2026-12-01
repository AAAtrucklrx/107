import { useEffect, useRef, useState } from "react";
import { KeyRound, RotateCcw, Trash2 } from "lucide-react";
import { isAndroidMobile, SchoolLogin } from "../lib/mobile";
import { useSession } from "../session/SessionProvider";
import { useWorkspaceActive } from "./WorkspaceActivity";
import type { SchoolSaveResult } from "../../../mobile/src/login/controller";

/** The main WebView receives only an enabled flag; credentials stay in the native school process. */
export function SchoolAutofillSetting() {
  const { mobile, mobileState, disableAutomaticLogin } = useSession();
  const available = mobile && isAndroidMobile();
  const active = useWorkspaceActive();
  const [enabled, setEnabled] = useState<boolean | null>(null);
  const [saveResult, setSaveResult] = useState<SchoolSaveResult>();
  const [readError, setReadError] = useState(false);
  const [retry, setRetry] = useState(0);
  const [deleting, setDeleting] = useState(false);
  const [notice, setNotice] = useState("");
  const readRevision = useRef(0);
  const deletionRevision = useRef(0);
  const deletingRef = useRef(false);

  useEffect(() => () => { deletionRevision.current++; }, []);
  useEffect(() => {
    const revision = ++readRevision.current;
    if (available && active && !deleting) {
      setReadError(false);
      void SchoolLogin.savedAccount().then((state) => {
        if (revision === readRevision.current) { setEnabled(state.enabled === true); setSaveResult(state.saveResult); }
      }).catch(() => {
        if (revision === readRevision.current) { setEnabled(null); setSaveResult(undefined); setReadError(true); }
      });
    }
    return () => { readRevision.current++; };
  }, [available, active, mobileState?.phase, deleting, retry]);

  const forget = async () => {
    if (deletingRef.current) return;
    deletingRef.current = true;
    const revision = ++deletionRevision.current;
    readRevision.current++;
    setDeleting(true); setNotice("");
    try {
      await disableAutomaticLogin();
      if (revision !== deletionRevision.current) return;
      setEnabled(false); setSaveResult(undefined); setReadError(false);
      setNotice("已关闭密码自动填充并删除本机保存的账号密码，当前 App 登录保持不变。");
    } catch {
      if (revision === deletionRevision.current) setNotice("删除未完成，请重试。");
    } finally {
      if (revision === deletionRevision.current) { deletingRef.current = false; setDeleting(false); }
    }
  };

  if (!available) return null;
  return <section className="profile-settings" aria-labelledby="school-autofill-title">
    <h2 id="school-autofill-title"><KeyRound size={15} aria-hidden="true" /> 本机密码自动填充</h2>
    <p className="profile-data-note">{readError ? "暂时无法读取" : enabled === null ? "正在读取…" : enabled ? "已开启" : "未开启"}</p>
    <p className="profile-data-note">账号密码仅加密保存在这台设备。已开启时，学校登录页会自动填充，并在表单就绪后提交一次；学校要求短信或验证码时，仍需你完成验证。</p>
    {enabled === false && <p className="profile-data-note">未保存密码时仍会尝试复用学校会话；需要密码时，请手动连接学校。在学校登录页勾选「在本机保存账号并自动登录」，验证成功后开启。</p>}
    {enabled === false && saveResult === "no_candidate" && <p className="profile-data-note" role="status">本次登录成功，但没有取得可保存的密码，自动填充仍未开启。请在学校密码登录时勾选保存并完成登录。</p>}
    {enabled === false && saveResult === "storage_failed" && <p className="profile-data-note" role="status">本次登录成功，但密码未能保存在本机，自动填充仍未开启。请在下次学校登录时重试保存。</p>}
    {enabled === true && <button type="button" disabled={deleting} onClick={() => void forget()}><Trash2 size={20} aria-hidden="true" /><span>{deleting ? "正在删除…" : "关闭并删除已保存账号"}</span></button>}
    {readError && <button type="button" onClick={() => { setNotice(""); setRetry(value => value + 1); }}><RotateCcw size={20} aria-hidden="true" /><span>重试读取自动登录状态</span></button>}
    {notice && <p className="profile-data-note" role="status">{notice}</p>}
  </section>;
}

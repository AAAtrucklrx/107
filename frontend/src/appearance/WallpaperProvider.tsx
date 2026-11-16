import { createContext, useContext, useEffect, useRef, useState, type ReactNode } from "react";
import { validWallpaper, wallpaperStore, type WallpaperMode, type WallpaperRecord } from "./wallpaperStore";
const Context = createContext({ mode: "cloud" as WallpaperMode, ready: false, busy: false, error: "", hasCustom: false, choose: (_mode: WallpaperMode) => {}, upload: async (_file: File) => {}, remove: () => {} });
export const useWallpaper = () => useContext(Context);
export function WallpaperProvider({ children }: { children: ReactNode }) {
  const [record, setRecord] = useState<WallpaperRecord>({ mode: "cloud" });
  const [ready, setReady] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const changing = useRef(false);
  useEffect(() => {
    let alive = true;
    void wallpaperStore().then(saved => {
      if (alive && saved && ["cloud", "plain", "custom"].includes(saved.mode)) {
        const image = saved.image instanceof Blob && validWallpaper(saved.image) ? saved.image : undefined;
        setRecord({ mode: saved.mode === "custom" && !image ? "cloud" : saved.mode, image });
      }
    }).catch(() => {}).finally(() => { if (alive) setReady(true); });
    return () => { alive = false; };
  }, []);
  useEffect(() => {
    const url = record.mode === "custom" && record.image ? URL.createObjectURL(record.image) : undefined;
    const root = document.documentElement;
    root.dataset.wallpaper = record.mode;
    root.style.setProperty("--wallpaper-image", url ? `url("${url}")` : "var(--wallpaper-default-image)");
    return () => { if (url) URL.revokeObjectURL(url); delete root.dataset.wallpaper; root.style.removeProperty("--wallpaper-image"); };
  }, [record]);
  const save = async (next: WallpaperRecord) => {
    try { await wallpaperStore(next); setRecord(next); setError(""); }
    catch { setError("本机未能保存背景，请检查存储空间后重试。"); }
  };
  const change = async (next: WallpaperRecord) => {
    if (!ready || changing.current) return;
    changing.current = true; setBusy(true);
    try { await save(next); } finally { changing.current = false; setBusy(false); }
  };
  const upload = async (file: File) => {
    if (!ready || changing.current) return;
    if (!validWallpaper(file)) { setError("请选择 15 MB 以内的 JPG、PNG 或 WebP 图片。"); return; }
    changing.current = true; setBusy(true);
    const url = URL.createObjectURL(file);
    try {
      await new Promise<void>((resolve, reject) => { const img = new Image(); img.onload = () => resolve(); img.onerror = reject; img.src = url; });
      await save({ mode: "custom", image: file });
    } catch { setError("这张图片无法读取，请换一张图片。"); }
    finally { URL.revokeObjectURL(url); changing.current = false; setBusy(false); }
  };
  return <Context.Provider value={{ mode: record.mode, ready, busy, error, hasCustom: !!record.image,
    choose: mode => { if (mode !== "custom" || record.image) void change({ ...record, mode }); }, upload,
    remove: () => { void change({ mode: record.mode === "custom" ? "cloud" : record.mode }); },
  }}>{children}</Context.Provider>;
}

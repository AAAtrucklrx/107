import { useRef } from "react";
import { useWallpaper } from "./WallpaperProvider";
export function WallpaperPicker() {
  const { mode, ready, busy, error, hasCustom, choose, upload, remove } = useWallpaper();
  const input = useRef<HTMLInputElement>(null);
  return <section className="wallpaper-settings" aria-labelledby="wallpaper-title">
    <h2 id="wallpaper-title">页面背景</h2>
    <div className="wallpaper-options" role="group" aria-label="页面背景">
      <button type="button" aria-pressed={mode === "cloud"} disabled={!ready || busy} onClick={() => choose("cloud")}><span className="wallpaper-thumb wallpaper-thumb--cloud" />默认壁纸</button>
      <button type="button" aria-pressed={mode === "plain"} disabled={!ready || busy} onClick={() => choose("plain")}><span className="wallpaper-thumb wallpaper-thumb--plain" />纯色</button>
      <button type="button" aria-pressed={mode === "custom"} disabled={!ready || busy} onClick={() => hasCustom ? choose("custom") : input.current?.click()}><span className="wallpaper-thumb wallpaper-thumb--custom">＋</span>自选图片</button>
    </div>
    <input ref={input} className="wallpaper-file" type="file" accept="image/jpeg,image/png,image/webp" aria-label="选择本机背景图片" disabled={!ready || busy} onChange={event => { const file = event.target.files?.[0]; event.target.value = ""; if (file) void upload(file); }} />
    {hasCustom && <div className="wallpaper-actions"><button type="button" disabled={busy} onClick={() => input.current?.click()}>更换图片</button><button type="button" disabled={busy} onClick={remove}>移除自选图片</button></div>}
    <p>默认壁纸随模式切换：浅色 · 云间闲趣，深色 · 旷野暮色。</p>
    <p>{busy ? "正在保存背景…" : "自选图片仅保存在本机 · JPG / PNG / WebP · 最大 15 MB"}</p>
    {error && <p role="alert">{error}</p>}
  </section>;
}

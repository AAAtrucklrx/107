import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { WallpaperProvider } from "./WallpaperProvider";
import { WallpaperPicker } from "./WallpaperPicker";
import { validWallpaper, wallpaperStore } from "./wallpaperStore";
vi.mock("./wallpaperStore", async importOriginal => ({ ...await importOriginal<typeof import('./wallpaperStore')>(), wallpaperStore: vi.fn() }));
beforeEach(() => { vi.mocked(wallpaperStore).mockReset().mockResolvedValue(undefined); });
afterEach(cleanup);
test("defaults to cloud, saves plain choice and keeps the theme", async () => {
 document.documentElement.dataset.theme = "dark";
 render(<WallpaperProvider><WallpaperPicker /></WallpaperProvider>);
 const plain = screen.getByRole('button', {name:'纯色'});
 await waitFor(() => expect(plain).toBeEnabled());
 expect(document.documentElement.dataset.wallpaper).toBe('cloud');
 fireEvent.click(plain);
 await waitFor(() => expect(document.documentElement.dataset.wallpaper).toBe('plain'));
 expect(wallpaperStore).toHaveBeenLastCalledWith({mode:'plain'});
 expect(document.documentElement.dataset.theme).toBe('dark');
});
test("restores a saved choice and preserves it when saving fails", async () => {
 vi.mocked(wallpaperStore).mockResolvedValueOnce({mode:'plain'}).mockRejectedValue(new Error('quota'));
 render(<WallpaperProvider><WallpaperPicker /></WallpaperProvider>);
 await waitFor(() => expect(screen.getByRole('button',{name:'纯色'})).toHaveAttribute('aria-pressed','true'));
 fireEvent.click(screen.getByRole('button',{name:'默认壁纸'}));
 expect(await screen.findByRole('alert')).toHaveTextContent('未能保存');
 expect(document.documentElement.dataset.wallpaper).toBe('plain');
});
test("accepts only bounded local raster images", () => {
 expect(validWallpaper(new Blob(['image'],{type:'image/png'}))).toBe(true);
 expect(validWallpaper(new Blob(['<svg/>'],{type:'image/svg+xml'}))).toBe(false);
 expect(validWallpaper(new Blob([],{type:'image/jpeg'}))).toBe(false);
 expect(validWallpaper(new Blob([new Uint8Array(16*1024*1024)],{type:'image/webp'}))).toBe(false);
});

export type WallpaperMode = "cloud" | "plain" | "custom";
export type WallpaperRecord = { mode: WallpaperMode; image?: Blob };
function database(): Promise<IDBDatabase> {
  return new Promise((resolve, reject) => {
    const request = indexedDB.open("xiaowa-appearance", 1);
    request.onupgradeneeded = () => request.result.createObjectStore("preferences");
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(request.error);
  });
}
export async function wallpaperStore(value?: WallpaperRecord): Promise<WallpaperRecord | undefined> {
  const db = await database();
  return new Promise((resolve, reject) => {
    const transaction = db.transaction("preferences", value ? "readwrite" : "readonly");
    const store = transaction.objectStore("preferences");
    const request = value ? store.put(value, "wallpaper") : store.get("wallpaper");
    transaction.oncomplete = () => { db.close(); resolve(value ?? request.result); };
    transaction.onerror = transaction.onabort = () => { db.close(); reject(transaction.error); };
  });
}
export function validWallpaper(file: Blob) {
  return ["image/jpeg", "image/png", "image/webp"].includes(file.type) && file.size > 0 && file.size <= 15 * 1024 * 1024;
}

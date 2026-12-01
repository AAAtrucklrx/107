export function isLoopbackHostname(value) {
  if (typeof value !== "string") return false;
  const hostname = value.toLowerCase().replace(/^\[|\]$/g, "");
  if (hostname === "localhost" || hostname === "::1" || hostname === "0:0:0:0:0:0:0:1") return true;
  const octets = hostname.split(".");
  return octets.length === 4 && octets[0] === "127" &&
    octets.every((octet) => /^(0|[1-9]\d{0,2})$/.test(octet) && Number(octet) <= 255);
}

export function isPublicHttpsUrl(value) {
  if (typeof value !== "string" || value.trim() !== value) return false;
  try {
    const url = new URL(value);
    return url.protocol === "https:" && !url.username && !url.password &&
      !isLoopbackHostname(url.hostname) && !["0.0.0.0", "[::]"].includes(url.hostname) &&
      !url.pathname.startsWith("/__local-downloads");
  } catch {
    return false;
  }
}

export function hasSafeLocalDownload(apk) {
  const local = apk?.localPreview;
  return typeof apk?.fileName === "string" && /^[a-zA-Z0-9][a-zA-Z0-9._-]*\.apk$/.test(apk.fileName) &&
    local?.enabled === true && local.loopbackOnly === true && local.includeInPublicBuild === false &&
    local.route === `/__local-downloads/${apk.fileName}` &&
    local.repositoryRelativePath === `mobile/artifacts/${apk.fileName}`;
}

export function resolveDownload(resourceManifest, { dev = false, hostname = "", localStatus } = {}) {
  const apk = resourceManifest?.apk;
  const result = { available: false, href: null, label: "下载 Android APK", note: "公开下载尚未批准，当前为本地候选版本。", isPublic: false };
  if (apk?.publiclyApproved === true && isPublicHttpsUrl(apk.publicUrl)) {
    return { ...result, available: true, href: apk.publicUrl, note: "Android 安装包已开放下载。", isPublic: true };
  }
  if (dev && isLoopbackHostname(hostname) && hasSafeLocalDownload(apk)) {
    if (localStatus?.available === true) {
      return { ...result, available: true, href: apk.localPreview.route, note: "本地候选版本已校验，仅供本机预览；尚未公开发布。" };
    }
    return { ...result, note: localStatus === undefined
      ? "正在校验本地安装包，完成后可下载。"
      : "本地安装包不可用或校验未通过，暂时无法下载。" };
  }
  if (apk?.publiclyApproved === true) result.note = "公开下载地址尚未配置完成，暂时无法下载。";
  return result;
}

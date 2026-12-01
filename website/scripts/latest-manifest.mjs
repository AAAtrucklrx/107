export const latestPath = "downloads/latest.json";

export function latestFromResources({ apk }) {
  const { version: versionName, versionCode, fileName, publicUrl: apkUrl, sha256,
    bytes: size, publishedAt, releaseNotes } = apk;
  if (apk.publiclyApproved !== true ||
      typeof versionName !== "string" || !/^\d+\.\d+\.\d+$/.test(versionName) ||
      !Number.isSafeInteger(versionCode) || versionCode < 1 ||
      fileName !== `xiaowa-${versionName}-release.apk` ||
      apkUrl !== `https://xn--fiqy8y78zk5k.com/downloads/${fileName}` ||
      typeof sha256 !== "string" || !/^[a-f0-9]{64}$/.test(sha256) ||
      !Number.isSafeInteger(size) || size < 1 ||
      typeof publishedAt !== "string" || !/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})$/.test(publishedAt) ||
      !Number.isFinite(Date.parse(publishedAt)) ||
      !Array.isArray(releaseNotes) || releaseNotes.some((note) => typeof note !== "string" || !note.trim())) {
    throw new Error("APK 更新清单缺少有效的版本、官网地址、校验信息或发布说明");
  }
  return { versionName, versionCode, fileName, apkUrl, sha256, size, publishedAt, releaseNotes };
}

import { readFile } from "node:fs/promises";
import { createReadStream } from "node:fs";
import { createHash } from "node:crypto";
import { isDeepStrictEqual } from "node:util";
import { fileURLToPath } from "node:url";
import { hasSafeLocalDownload, isPublicHttpsUrl, resolveDownload } from "../src/download.js";
import { latestFromResources, latestPath } from "./latest-manifest.mjs";

function hasValue(value) {
  if (typeof value === "string") return value.trim().length > 0;
  if (value && typeof value === "object") return Object.values(value).some(hasValue);
  return value === true;
}

export function checkRelease({ resources, support, privacy }) {
  const problems = [];
  if (resources?.apk?.publiclyApproved !== true) problems.push("APK 公开发布尚未批准；正式上线需要用户确认。");
  if (!isPublicHttpsUrl(resources?.apk?.publicUrl)) problems.push("缺少已确认的 HTTPS 公开下载地址（publicUrl）。");
  if (!hasValue(resources?.apk?.publishedAt)) problems.push("公开发布日期尚未确认，不能使用构建日期代替。");
  if (!hasValue(support?.publicContact)) problems.push("缺少公开支持联系渠道（publicContact）。");
  if (!isPublicHttpsUrl(privacy?.formalPolicyUrl)) problems.push("缺少正式隐私政策 HTTPS URL（formalPolicyUrl）。");
  for (const [label, data] of [["支持资料", support], ["隐私资料", privacy]]) {
    if (!Array.isArray(data?.missingFields)) {
      problems.push(`${label}的待确认资料清单缺失。`);
      continue;
    }
    for (const field of data.missingFields) {
      if (!hasValue(field.value)) problems.push(`${label}未补齐：${field.label ?? field.id ?? "未命名字段"}。`);
    }
  }
  return problems;
}

async function checkBuiltUpdate(resources) {
  const expected = latestFromResources(resources);
  const built = JSON.parse(await readFile(new URL(`../dist/client/${latestPath}`, import.meta.url), "utf8"));
  if (!isDeepStrictEqual(built, expected) || resolveDownload(resources).href !== expected.apkUrl) {
    throw new Error("构建产物的 latest.json 与官网当前发布版本或下载按钮不一致");
  }
  if (!hasSafeLocalDownload(resources.apk)) throw new Error("本地 APK 路径不符合发布规则");
  const hash = createHash("sha256");
  let size = 0;
  for await (const chunk of createReadStream(new URL(`../../mobile/artifacts/${expected.fileName}`, import.meta.url))) {
    hash.update(chunk);
    size += chunk.length;
  }
  if (size !== expected.size || hash.digest("hex") !== expected.sha256) {
    throw new Error("latest.json 中的文件大小或 SHA-256 与实际 APK 不一致");
  }
}

async function main() {
  try {
    const [resources, support, privacy] = await Promise.all(["resources.json", "support.json", "privacy-summary.json"].map(async (name) =>
      JSON.parse(await readFile(new URL(`../content/${name}`, import.meta.url), "utf8"))));
    const problems = checkRelease({ resources, support, privacy });
    if (problems.length) {
      console.error(`正式发布检查未通过（${problems.length} 项）：\n${problems.map((problem) => `- ${problem}`).join("\n")}\n本地预览与 build 可继续；本检查不会发布文件。`);
      process.exitCode = 1;
    } else {
      await checkBuiltUpdate(resources);
      console.log("正式发布资料、latest.json、下载地址和实际 APK 校验通过。");
    }
  } catch (error) {
    console.error(`正式发布检查无法读取内容资料：${error.message}`);
    process.exitCode = 1;
  }
}

if (process.argv[1] === fileURLToPath(import.meta.url)) await main();

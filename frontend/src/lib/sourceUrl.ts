export function parseSourceUrl(value: string | null | undefined): URL | undefined {
  if (!value || !/^https?:\/\//i.test(value)) return undefined;
  try {
    const url = new URL(value);
    return url.hostname && !url.username && !url.password ? url : undefined;
  } catch {
    return undefined;
  }
}

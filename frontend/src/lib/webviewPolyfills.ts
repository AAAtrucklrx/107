/**
 * Minimal ES2021/ES2022 runtime polyfills for older Android System WebViews
 * (Chrome 80–97) where third-party bundles (remark/rehype, Radix, etc.) may
 * invoke Object.hasOwn, Array/String.prototype.at, replaceAll, or structuredClone.
 */
if (typeof Object.hasOwn !== "function") {
  Object.defineProperty(Object, "hasOwn", {
    value(target: object, key: PropertyKey): boolean {
      return Object.prototype.hasOwnProperty.call(Object(target), key);
    },
    configurable: true,
    writable: true,
  });
}

if (typeof Array.prototype.at !== "function") {
  Object.defineProperty(Array.prototype, "at", {
    value<T>(this: T[], index: number): T | undefined {
      const len = this.length;
      const n = Math.trunc(index) || 0;
      const k = n < 0 ? len + n : n;
      return k < 0 || k >= len ? undefined : this[k];
    },
    configurable: true,
    writable: true,
  });
}

if (typeof String.prototype.at !== "function") {
  Object.defineProperty(String.prototype, "at", {
    value(this: string, index: number): string | undefined {
      const len = this.length;
      const n = Math.trunc(index) || 0;
      const k = n < 0 ? len + n : n;
      return k < 0 || k >= len ? undefined : this.charAt(k);
    },
    configurable: true,
    writable: true,
  });
}

if (typeof String.prototype.replaceAll !== "function") {
  Object.defineProperty(String.prototype, "replaceAll", {
    value(this: string, search: string | RegExp, replacement: string): string {
      if (search instanceof RegExp) {
        if (!search.global) throw new TypeError("replaceAll requires a global RegExp");
        return this.replace(search, replacement);
      }
      return this.split(String(search)).join(String(replacement));
    },
    configurable: true,
    writable: true,
  });
}

if (typeof globalThis.structuredClone !== "function") {
  Object.defineProperty(globalThis, "structuredClone", {
    value<T>(value: T): T {
      return value === undefined ? value : JSON.parse(JSON.stringify(value));
    },
    configurable: true,
    writable: true,
  });
}

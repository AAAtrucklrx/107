// SPDX-License-Identifier: MIT
// Adapted from iloveqjh/naiwa-companion (Copyright (c) 2026 iloveqjh):
// src/HeadPressMotion.cs, src/Animation.cs and src/Painter.cs.
// Full license and the separate original-artwork notice: frontend/public/naiwa/THIRD-PARTY-NOTICES.md.

export const clamp = (value, minimum, maximum) => Math.max(minimum, Math.min(maximum, Number.isFinite(value) ? value : 0));

/** Elapsed-time spring, integrated in small steps even after a delayed frame. */
export class HeadPressMotion {
  constructor() { this.cancel(); }
  get active() { return this.held || Math.abs(this.amount) > .0001 || Math.abs(this.velocity) > .001; }
  begin(now) { this.held = true; this.target = 0; this.previous = now; this.demoAt = -1; }
  pull(pixels, bodyHeight) {
    if (this.held) this.target = .28 * Math.tanh(Math.max(0, pixels) / Math.max(30, bodyHeight * .24));
  }
  release() { this.held = false; this.target = 0; this.demoAt = -1; }
  demo(now) { this.begin(now); this.demoAt = now; }
  cancel() { this.held = false; this.target = this.amount = this.velocity = 0; this.previous = this.demoAt = -1; }
  advance(now) {
    const dt = this.previous < 0 ? 0 : clamp(now - this.previous, 0, .08);
    this.previous = now;
    if (this.demoAt >= 0) {
      const time = now - this.demoAt;
      if (time >= .76) this.release();
      else this.pull(100 * clamp(time / .3, 0, 1), 300);
    }
    const count = Math.max(1, Math.ceil(dt / .004));
    for (let i = 0; i < count; i += 1) {
      const step = dt / count;
      this.velocity += ((this.target - this.amount) * (this.held ? 480 : 240) - this.velocity * (this.held ? 40 : 12.5)) * step;
      this.amount += this.velocity * step;
    }
    if (!this.held && Math.abs(this.amount) < .0003 && Math.abs(this.velocity) < .004) this.amount = this.velocity = 0;
  }
}

export function bellyAmount(time) {
  if (time < 0 || time > 1.05) return 0;
  return time < .11 ? .45 * Math.sin(time / .11 * Math.PI / 2) : .45 * Math.exp(-5.5 * (time - .11)) * Math.cos(20 * (time - .11));
}

export function easeGaze(current, target, dt) {
  return current + (clamp(target, -1, 1) - current) * (1 - Math.exp(-clamp(dt, 0, .08) * 12));
}

/** Local inverse warp: resample existing pixels, never paint replacement eyes. */
export function warpPixels(pixels, width, height, { gazeX = 0, gazeY = 0, belly = 0 } = {}) {
  const output = new Uint8ClampedArray(pixels);
  const regions = [];
  if (Math.abs(gazeX) + Math.abs(gazeY) > .0005) regions.push({ eye: true, cx: width * .431, cy: height * .185, rx: width * .029, ry: height * .024 });
  if (Math.abs(belly) > .0005) regions.push({ eye: false, cx: width * .5, cy: height * .575, rx: width * .33, ry: height * .195 });
  for (const { eye, cx, cy, rx, ry } of regions) {
    const left = Math.max(0, Math.floor(cx - rx)), right = Math.min(width - 2, Math.floor(cx + rx));
    const top = Math.max(0, Math.floor(cy - ry)), bottom = Math.min(height - 2, Math.floor(cy + ry));
    for (let y = top; y <= bottom; y += 1) for (let x = left; x <= right; x += 1) {
      const nx = (x - cx) / rx, ny = (y - cy) / ry, radius = nx * nx + ny * ny;
      if (radius >= 1) continue;
      const weight = eye ? Math.pow(1 - radius, .65) : (1 - radius) ** 2 * belly;
      const sx = clamp(eye ? x - clamp(gazeX, -1, 1) * width * .0083 * weight : x + (x - cx) * weight, 0, width - 1.001);
      const sy = clamp(eye ? y - clamp(gazeY, -1, 1) * height * .0055 * weight : y + (y - cy) * weight * .65, 0, height - 1.001);
      const px = Math.floor(sx), py = Math.floor(sy), fx = sx - px, fy = sy - py;
      const source = (py * width + px) * 4, destination = (y * width + x) * 4;
      for (let channel = 0; channel < 4; channel += 1) {
        const upper = pixels[source + channel] * (1 - fx) + pixels[source + 4 + channel] * fx;
        const lower = pixels[source + width * 4 + channel] * (1 - fx) + pixels[source + width * 4 + 4 + channel] * fx;
        output[destination + channel] = upper * (1 - fy) + lower * fy;
      }
    }
  }
  return output;
}

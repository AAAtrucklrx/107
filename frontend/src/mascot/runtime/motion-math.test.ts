import { describe, expect, it } from 'vitest';
import { HeadPressMotion, bellyAmount, easeGaze, warpPixels } from './motion-math.js';

function holdAndRelease(fps: number) {
  const spring = new HeadPressMotion();
  spring.begin(0);
  spring.pull(100, 300);
  for (let frame = 1; frame <= fps; frame += 1) spring.advance(frame / fps);
  const heldAmount = spring.amount;
  spring.release();
  let minimum = 0;
  for (let frame = fps + 1; frame <= fps * 5; frame += 1) {
    spring.advance(frame / fps);
    minimum = Math.min(minimum, spring.amount);
  }
  return { spring, heldAmount, minimum };
}

describe('original-image motion math', () => {
  it('settles a head press to the same depth across frame rates and rebounds to rest', () => {
    const slow = holdAndRelease(30);
    const fast = holdAndRelease(144);
    expect(slow.heldAmount).toBeGreaterThan(.20);
    expect(slow.heldAmount).toBeLessThan(.28);
    expect(Math.abs(slow.heldAmount - fast.heldAmount)).toBeLessThan(.001);
    for (const result of [slow, fast]) {
      expect(result.minimum).toBeLessThan(0);
      expect(result.spring.amount).toBe(0);
      expect(result.spring.velocity).toBe(0);
      expect(result.spring.active).toBe(false);
    }
  });

  it('uses elapsed-time gaze easing and a bounded belly response', () => {
    let slow = 0, fast = 0;
    for (let frame = 0; frame < 15; frame += 1) slow = easeGaze(slow, 1, 1 / 30);
    for (let frame = 0; frame < 60; frame += 1) fast = easeGaze(fast, 1, 1 / 120);
    expect(slow).toBeCloseTo(fast, 12);
    expect(slow).toBeGreaterThan(0);
    expect(slow).toBeLessThan(1);
    expect(bellyAmount(0)).toBe(0);
    expect(bellyAmount(.11)).toBeCloseTo(.45, 12);
    expect(bellyAmount(1.2)).toBe(0);
  });

  it('leaves original pixels intact outside the eye and belly ellipses', () => {
    const width = 288, height = 368;
    const original = new Uint8ClampedArray(width * height * 4);
    for (let y = 0; y < height; y += 1) for (let x = 0; x < width; x += 1) {
      const index = (y * width + x) * 4;
      original.set([x % 256, y % 256, 127, 255], index);
    }
    const before = original.slice();
    const unchanged = warpPixels(original, width, height);
    expect(unchanged.every((value, index) => value === original[index])).toBe(true);
    const warped = warpPixels(original, width, height, { gazeX: 1, gazeY: -.5, belly: .45 });
    expect(original.every((value, index) => value === before[index])).toBe(true);
    let changed = 0, changesOutside = 0;
    for (let y = 0; y < height; y += 1) for (let x = 0; x < width; x += 1) {
      const eyeRadius = ((x - width * .431) / (width * .029)) ** 2 + ((y - height * .185) / (height * .024)) ** 2;
      const bellyRadius = ((x - width * .5) / (width * .33)) ** 2 + ((y - height * .575) / (height * .195)) ** 2;
      for (let channel = 0; channel < 4; channel += 1) {
        const index = (y * width + x) * 4 + channel;
        if (warped[index] !== original[index]) {
          changed += 1;
          if (eyeRadius >= 1 && bellyRadius >= 1) changesOutside += 1;
        }
      }
    }
    expect(changed).toBeGreaterThan(0);
    expect(changesOutside).toBe(0);
  });
});

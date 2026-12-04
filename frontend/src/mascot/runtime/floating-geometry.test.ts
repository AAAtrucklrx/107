import { describe, expect, it } from 'vitest';
import { constrain, dockSideAt, dockedX, fittedPetSize, gestureIntent, petBounds, relativePoint, restoredPoint } from './floating-geometry.mjs';

describe('floating pet geometry', () => {
  it('keeps the full pet between the header, composer and horizontal screen edges', () => {
    const width = 390, height = 844, petWidth = 126, petHeight = petWidth * 368 / 288;
    const bounds = petBounds(width, height, petWidth, petHeight, 80, 190);
    for (const point of [{ x: -1000, y: -1000 }, { x: 1000, y: 1000 }, { x: 50, y: 200 }]) {
      const safe = constrain(point, bounds);
      expect(safe.x).toBeGreaterThanOrEqual(0);
      expect(safe.x + petWidth).toBeLessThanOrEqual(width);
      expect(safe.y).toBeGreaterThanOrEqual(80);
      expect(safe.y + petHeight).toBeLessThanOrEqual(height - 190);
    }
  });

  it('docks within 24 CSS pixels of either edge and exposes 43 percent of each pet size', () => {
    for (const width of [320, 844]) for (const size of [100, 126, 154]) {
      expect(dockSideAt(24, width, size)).toBe('left');
      expect(dockSideAt(25, width, size)).toBeNull();
      expect(dockSideAt(width - size - 24, width, size)).toBe('right');
      expect(dockSideAt(width - size - 25, width, size)).toBeNull();
      expect(dockedX('left', width, size) + size).toBeCloseTo(size * .43);
      expect(width - dockedX('right', width, size)).toBeCloseTo(size * .43);
    }
  });

  it('fits a short keyboard viewport and never produces reversed drag bounds', () => {
    const height = 330, top = 76, bottom = 170;
    const size = fittedPetSize(154, height - top - bottom);
    expect(size).toBeLessThan(154);
    const bounds = petBounds(320, height, size, size * 368 / 288, top, bottom);
    expect(bounds.maxX).toBeGreaterThanOrEqual(bounds.minX);
    expect(bounds.maxY).toBeGreaterThanOrEqual(bounds.minY);
    expect(bounds.minY + size * 368 / 288).toBeLessThanOrEqual(height - bottom);
    const cramped = petBounds(44, 70, 44, 44 * 368 / 288, 76, 170);
    const point = constrain({ x: 100, y: -100 }, cramped);
    expect(Number.isFinite(point.x) && Number.isFinite(point.y)).toBe(true);
    expect(cramped.maxX).toBeGreaterThanOrEqual(cramped.minX);
    expect(cramped.maxY).toBeGreaterThanOrEqual(cramped.minY);
  });

  it('restores the same relative position on a different viewport and clamps corrupt saved values', () => {
    const phone = petBounds(390, 844, 126, 161, 76, 180);
    const tablet = petBounds(1024, 768, 154, 197, 80, 110);
    const initial = restoredPoint({ rx: .31, ry: .72 }, phone);
    const saved = relativePoint(initial, phone);
    const restored = restoredPoint(saved, tablet);
    expect(relativePoint(restored, tablet).rx).toBeCloseTo(.31, 12);
    expect(relativePoint(restored, tablet).ry).toBeCloseTo(.72, 12);
    expect(restoredPoint({ rx: Infinity, ry: -10 }, tablet)).toEqual({ x: tablet.maxX, y: tablet.minY });
    expect(restoredPoint({ rx: 'not-a-number', ry: null }, tablet)).toEqual({ x: tablet.minX, y: tablet.minY });
    const collapsed = { minX: 7, maxX: 7, minY: 72, maxY: 72 };
    expect(relativePoint({ x: 7, y: 72 }, collapsed)).toEqual({ rx: 0, ry: 0 });
  });

  it('keeps touch jitter pending and distinguishes downward head pressing from body or sideways dragging', () => {
    expect(gestureIntent(3, 3, true)).toBe('pending');
    expect(gestureIntent(0, 9, true)).toBe('pending');
    expect(gestureIntent(2, 25, true)).toBe('head');
    expect(gestureIntent(2, 25, false)).toBe('drag');
    expect(gestureIntent(25, 3, true)).toBe('drag');
    expect(gestureIntent(0, -25, true)).toBe('drag');
  });
});

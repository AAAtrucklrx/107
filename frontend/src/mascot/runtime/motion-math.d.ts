export function clamp(value: number, minimum: number, maximum: number): number;

export class HeadPressMotion {
  held: boolean;
  amount: number;
  velocity: number;
  readonly active: boolean;
  begin(now: number): void;
  pull(pixels: number, bodyHeight: number): void;
  release(): void;
  demo(now: number): void;
  cancel(): void;
  advance(now: number): void;
}

export function bellyAmount(time: number): number;
export function easeGaze(current: number, target: number, dt: number): number;
export function warpPixels(
  pixels: Uint8ClampedArray,
  width: number,
  height: number,
  options?: { gazeX?: number; gazeY?: number; belly?: number },
): Uint8ClampedArray;

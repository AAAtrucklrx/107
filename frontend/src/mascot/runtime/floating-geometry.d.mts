export type Point = { x: number; y: number };
export type Bounds = { minX: number; maxX: number; minY: number; maxY: number };
export function clamp(value: number, min: number, max: number): number;
export function fittedPetSize(preferred: number, availableHeight: number): number;
export function petBounds(width: number, height: number, petWidth: number, petHeight: number, topInset?: number, bottomInset?: number): Bounds;
export function constrain(point: Point, bounds: Bounds): Point;
export function restoredPoint(saved: { rx?: unknown; ry?: unknown }, bounds: Bounds): Point;
export function relativePoint(point: Point, bounds: Bounds): { rx: number; ry: number };
export function gestureIntent(dx: number, dy: number, isHead: boolean): "pending" | "head" | "drag";

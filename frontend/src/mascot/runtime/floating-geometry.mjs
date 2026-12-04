export const clamp = (value, min, max) => Math.max(min, Math.min(Math.max(min, max), value));

export function fittedPetSize(preferred, availableHeight) {
  return Math.min(preferred, Math.max(44, availableHeight * 288 / 368));
}

export function petBounds(width, height, petWidth, petHeight, topInset = 90, bottomInset = 150) {
  const minX = 7;
  const maxX = Math.max(minX, width - petWidth - 7);
  const minY = Math.min(topInset, Math.max(7, height - petHeight - 7));
  const maxY = Math.max(minY, height - bottomInset - petHeight);
  return { minX, maxX, minY, maxY };
}
export function constrain(point, bounds) {
  return { x: clamp(point.x, bounds.minX, bounds.maxX), y: clamp(point.y, bounds.minY, bounds.maxY) };
}
export function restoredPoint(saved, bounds) {
  return { x: bounds.minX + clamp(Number(saved?.rx) || 0, 0, 1) * (bounds.maxX - bounds.minX), y: bounds.minY + clamp(Number(saved?.ry) || 0, 0, 1) * (bounds.maxY - bounds.minY) };
}
export function relativePoint(point, bounds) {
  const fixed=constrain(point,bounds);
  return { rx:(fixed.x-bounds.minX)/Math.max(1,bounds.maxX-bounds.minX), ry:(fixed.y-bounds.minY)/Math.max(1,bounds.maxY-bounds.minY) };
}
export function gestureIntent(dx, dy, isHead) {
  if (Math.hypot(dx, dy) < 7) return 'pending';
  if (isHead && dy > 0 && dy > Math.abs(dx) * 1.15) return dy >= 10 ? 'head' : 'pending';
  return 'drag';
}

// The hit target and the painted body share this position on every viewport.
export function dockSideAt(x, width, petWidth) {
  const left = x;
  const right = width - x - petWidth;
  if (Math.min(left, right) > 24) return null;
  return left <= right ? 'left' : 'right';
}

export function dockedX(side, width, petWidth) {
  const visible = petWidth * .43;
  return side === 'left' ? visible - petWidth : width - visible;
}

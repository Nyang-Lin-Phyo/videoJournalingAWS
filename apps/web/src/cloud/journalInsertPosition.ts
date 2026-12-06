/** Manual insertions belong to the editable fixed canvas, not the recording continuation.
 * Use the largest vertical gap; if the canvas is full, overlap on the front layer
 * instead of creating a new sheet. All values are in physical millimetres. */
export type PositionedBox = { topMm?: number; y?: number; heightMm?: number; rotation?: number; widthPercent?: number; width: 'full' | 'wide' | 'half' };
export function nextBoxPosition(blocks: PositionedBox[], height: number): { topMm?: number } {
  const fixed = blocks.filter(b => b.topMm !== undefined);
  if (!fixed.length) return {}; // preserve legacy flow layout
  const size = Math.min(230, Math.max(1, height));
  const occupied = fixed.map(b => {
    const h = b.heightMm ?? 30;
    const w = 176 * (b.widthPercent ?? (b.width === 'full' ? 100 : b.width === 'wide' ? 75 : 50)) / 100;
    const angle = (b.rotation ?? 0) * Math.PI / 180;
    const half = (Math.abs(Math.cos(angle)) * h + Math.abs(Math.sin(angle)) * w) / 2;
    const center = b.topMm! + (b.y ?? 0) + h / 2;
    return [Math.max(0, center - half - 3), Math.min(230, center + half + 3)];
  }).filter(([a,b]) => b > a).sort((a,b) => a[0] - b[0]);
  const gaps: { start: number; end: number }[] = [];
  let cursor = 0;
  for (const [start,end] of occupied) {
    if (start > cursor) gaps.push({start:cursor,end:start});
    cursor = Math.max(cursor,end);
  }
  if (cursor < 230) gaps.push({start:cursor,end:230});
  const gap = gaps.sort((a,b) => (b.end-b.start)-(a.end-a.start))[0];
  const preferred = gap ? (gap.end-gap.start >= size ? gap.start : (gap.start+gap.end-size)/2) : (230-size)/2;
  return { topMm: Math.max(0, Math.min(Math.floor(230-size), Math.round(preferred))) };
}

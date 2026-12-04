export type TextHighlight = { highlight?: string; highlightStart?: number; highlightEnd?: number };
const clearedHighlight: TextHighlight = { highlight: undefined, highlightStart: undefined, highlightEnd: undefined };

export function highlightRange(text: string, { highlight, highlightStart, highlightEnd }: TextHighlight): { start: number; end: number } | null {
  if (!highlight) return null;
  if (highlightStart !== undefined && highlightEnd !== undefined) {
    const exact = selectedHighlight(text, highlightStart, highlightEnd);
    if (exact?.highlight === highlight) return { start: highlightStart, end: highlightEnd };
  }
  const first = text.indexOf(highlight);
  return first < 0 ? null : { start: first, end: first + highlight.length };
}

export function selectedHighlight(text: string, start: number, end: number): TextHighlight | null {
  if (!Number.isInteger(start) || !Number.isInteger(end) || start < 0 || end <= start || end > text.length) return null;
  const highlight = text.slice(start, end);
  if (!highlight.trim() || !isWellFormedUtf16(highlight)) return null;
  return { highlight, highlightStart: start, highlightEnd: end };
}

export function updateTextHighlight(oldText: string, newText: string, current: TextHighlight): TextHighlight {
  const { highlight, highlightStart, highlightEnd } = current;
  if (!highlight) return clearedHighlight;
  if (highlightStart === undefined || highlightEnd === undefined) {
    return newText.includes(highlight) ? { highlight, highlightStart: undefined, highlightEnd: undefined } : clearedHighlight;
  }
  const exactSelection = selectedHighlight(oldText, highlightStart, highlightEnd);
  if (!exactSelection || exactSelection.highlight !== highlight) return clearedHighlight;
  if (oldText !== newText && (occurrenceCount(oldText, highlight) > 1 || occurrenceCount(newText, highlight) > 1)) return clearedHighlight;
  let prefix = 0;
  while (prefix < oldText.length && prefix < newText.length && oldText[prefix] === newText[prefix]) prefix++;
  if (prefix < highlightEnd) return clearedHighlight;
  const next = selectedHighlight(newText, highlightStart, highlightEnd);
  return next?.highlight === highlight ? next : clearedHighlight;
}

function occurrenceCount(text: string, phrase: string): number {
  let count = 0;
  let from = 0;
  while (from <= text.length - phrase.length) {
    const found = text.indexOf(phrase, from);
    if (found < 0) break;
    count++;
    from = found + 1;
  }
  return count;
}

function isWellFormedUtf16(value: string): boolean {
  for (let i = 0; i < value.length; i++) {
    const code = value.charCodeAt(i);
    if (code >= 0xd800 && code <= 0xdbff) {
      const next = value.charCodeAt(i + 1);
      if (!(next >= 0xdc00 && next <= 0xdfff)) return false;
      i++;
    } else if (code >= 0xdc00 && code <= 0xdfff) return false;
  }
  return true;
}

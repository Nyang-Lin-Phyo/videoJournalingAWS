import { describe, it, expect } from 'vitest';
import { nextBoxPosition } from '../src/cloud/journalInsertPosition';

describe('manual journal box placement', () => {
  const first = { width: 'half' as const, topMm: 0, heightMm: 35 };
  const last = { width: 'half' as const, topMm: 160, heightMm: 45 };
  it('places a photo in the gap between separated transcripts', () => {
    expect(nextBoxPosition([first,last], 100)).toEqual({topMm:38});
  });
  it('keeps a large photo on the original canvas even when no full gap fits', () => {
    const {topMm} = nextBoxPosition([first,last],122);
    expect(topMm).toBeDefined();
    expect(topMm!).toBeGreaterThanOrEqual(0);
    expect(topMm!+122).toBeLessThanOrEqual(230);
  });
  it('does not send a manual insertion to the recording continuation', () => {
    expect(nextBoxPosition([first,last,{width:'full'}],20)).toEqual({topMm:38});
  });
  it('allows front-layer overlap on an occupied fixed page', () => {
    expect(nextBoxPosition([{width:'full',topMm:0,heightMm:230}],100)).toEqual({topMm:65});
  });
  it('keeps purely legacy pages in flow', () => {
    expect(nextBoxPosition([{width:'full'}],100)).toEqual({});
  });
});

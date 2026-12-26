import { HUB_RADIUS, windingRadius } from './spool-geometry';

describe('windingRadius', () => {
  it('follows the wound area, not the diameter', () => {
    expect(windingRadius(1000, 1000)).toBe(43);
    expect(windingRadius(500, 1000)).toBeCloseTo(32.2, 1);
    expect(windingRadius(0, 1000)).toBe(HUB_RADIUS);
  });

  it('never draws outside the spool or inside the hub', () => {
    expect(windingRadius(1200, 1000)).toBe(43);
    expect(windingRadius(-2, 1000)).toBe(HUB_RADIUS);
  });
});

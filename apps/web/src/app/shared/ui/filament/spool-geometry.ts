/** Side view of a spool in a 100 × 100 box: the winding shrinks as filament is used. */
export const HUB_RADIUS = 15;

const FULL_RADIUS = 43;

/** Radius of the wound filament for the grams left; `fullGrams` is the spool's nominal weight. */
export function windingRadius(grams: number, fullGrams: number): number {
  const share = fullGrams > 0 ? Math.min(1, Math.max(0, grams / fullGrams)) : 0;

  return Math.sqrt(HUB_RADIUS ** 2 + (FULL_RADIUS ** 2 - HUB_RADIUS ** 2) * share);
}

export const LIGHT_MARK = 'rgba(255, 255, 255, 0.62)';

/** Dark marks on light filament and light marks on dark filament, so both stay visible. */
export function markColour(filamentHex: string): string {
  const value = Number.parseInt(filamentHex.replace('#', ''), 16);
  const red = (value >> 16) & 255;
  const green = (value >> 8) & 255;
  const blue = value & 255;
  const brightness = (red * 299 + green * 587 + blue * 114) / 1000;

  return brightness > 150 ? '#767D78' : LIGHT_MARK;
}

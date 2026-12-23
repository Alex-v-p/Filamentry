export interface BoxSize {
  x: number;
  y: number;
  z: number;
}

export interface Dimensions {
  /** `"25 × 27 × 18"`, without a unit. */
  values: string;
  /** `null` means the file does not say; never assume millimetres. */
  unit: 'mm' | null;
  /** `"25 × 27 × 18 mm"` or `"25 × 27 × 18 (unit unknown)"`. */
  text: string;
}

export function formatDimensions(
  size: BoxSize | null | undefined,
  unit: 'mm' | null | undefined,
): Dimensions | null {
  if (!size || ![size.x, size.y, size.z].every((side) => Number.isFinite(side) && side >= 0)) {
    return null;
  }

  const values = [size.x, size.y, size.z]
    .map((side) => String(Number(side.toFixed(2))))
    .join(' × ');

  return {
    values,
    unit: unit ?? null,
    text: unit ? `${values} ${unit}` : `${values} (unit unknown)`,
  };
}

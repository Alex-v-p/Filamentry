/** Sizes in words (docs/design/D2.md, "Size and units"). */

const WHOLE_FROM_MM = 100;

/** `"12.5"`, `"25"`, `"108"`: one decimal at most below 100 mm, whole millimetres above. */
export function sideText(millimetres: number): string {
  const oneDecimal = Math.round(millimetres * 10) / 10;

  return String(oneDecimal < WHOLE_FROM_MM ? oneDecimal : Math.round(millimetres));
}

/** `"108 × 34 × 20 mm"` */
export function sizeText(sides: readonly number[]): string {
  return `${sides.map(sideText).join(' × ')} mm`;
}

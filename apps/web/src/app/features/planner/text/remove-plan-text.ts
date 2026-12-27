import type { components } from '../../../core/api/generated/api';

type Preview = components['schemas']['RemovePlanPreview'];

const grams = (value: string) => `${Math.round(Number(value))} g`;

export function removePlanText(found: Preview): string[] {
  const spools = found.freed.length;
  const freed =
    spools === 0
      ? ''
      : ` and ${grams(found.freed_g)} of reserved filament on ${spools === 1 ? '1 spool' : `${spools} spools`} becomes free`;
  const sentences = [
    `Order and times are removed${freed}. Printed plates, weights and earlier versions are kept.`,
  ];

  if (found.kept_for.length > 0) {
    sentences.push(
      `${grams(found.kept_g)} stays held for ${found.kept_for.join(', ')}. No print is stopped.`,
    );
  }

  return sentences;
}

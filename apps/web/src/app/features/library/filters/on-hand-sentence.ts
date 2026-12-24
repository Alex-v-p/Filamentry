/** What "Fits filament on hand" would give, under its choice (board G30.3). */
import type { components } from '../../../core/api/generated/api';

export function onHandSentence(counts: components['schemas']['OnHandCounts']): string {
  const { fits, does_not_fit, cannot_judge } = counts;
  const fitting = fits === 1 ? '1 model fits' : `${fits} models fit`;
  const sentence = `${fitting}, ${does_not_fit} ${does_not_fit === 1 ? 'doesn’t' : 'don’t'}.`;

  if (cannot_judge === 0) {
    return sentence;
  }

  return `${sentence} For ${cannot_judge} it’s unknown: something about the file, the spools or a slot isn’t known yet.`;
}

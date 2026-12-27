/**
 * Why a spool takes nothing new (docs/design/D5.md, "A print outside the plan and its spool"). The
 * same words everywhere. `print` is how the print is called, such as "the Two-tone label"; null when
 * it has no name.
 */

export type SpoolUse = 'in_use' | 'grams_unknown';

const WORDS: Record<SpoolUse, (print: string | null) => string> = {
  in_use: (print) =>
    `In use by ${print ?? 'a print outside the plan'}. Weigh it after the print, or confirm the print.`,
  grams_unknown: (print) =>
    `How much ${print ?? 'a print outside the plan'} used is unknown. Weigh it, or enter the grams.`,
};

export function spoolInUseText(use: SpoolUse, print: string | null): string {
  const words = WORDS[use](print);

  return words.charAt(0).toUpperCase() + words.slice(1);
}

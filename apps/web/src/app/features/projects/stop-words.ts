/** What the question before stopping a project says, and the message after it (D5). */
import type { components } from '../../core/api/generated/api';
import { formatGramsAmount } from '../../shared/ui/numbers/amounts';

export type StopPreview = components['schemas']['StopPreviewView'];

export type ProjectStopped = components['schemas']['ProjectStopped'];

const SMALL_NUMBERS = [
  'no',
  'one',
  'two',
  'three',
  'four',
  'five',
  'six',
  'seven',
  'eight',
  'nine',
  'ten',
  'eleven',
  'twelve',
];

const NOTHING_LOST = 'Finished pieces and history stay, and you can open the project again.';

const NOTHING_PRINTED = 'The model stays in your library, and you can open the project again.';

/** One text for each case of boards K27.13, K27.32 and K52.5. */
export function stopQuestion(preview: StopPreview): string {
  const sentences = [
    ...freedSentence(preview),
    ...keptSentences(preview),
    preview.has_prints ? NOTHING_LOST : NOTHING_PRINTED,
  ];

  // The first case of D5: nothing is reserved and nothing printed.
  if (sentences.length === 1 && !preview.has_prints) {
    sentences.unshift('Nothing is printed yet.');
  }

  return sentences.join(' ');
}

/** `"NAS enclosure stopped, 602 g is free again. 363 g stays reserved"` (K28.20, K28.25). */
export function stoppedMessage(name: string, answer: ProjectStopped | null): string {
  if (!answer) {
    return `${name} stopped`;
  }

  const freed = isSome(answer.freed_g) ? `, ${reserved(answer.freed_g)} is free again` : '';
  const kept = isSome(answer.kept_g) ? `. ${reserved(answer.kept_g)} stays reserved` : '';

  return `${name} stopped${freed}${kept}`;
}

function freedSentence({ prints_freed: prints, freed_g: grams }: StopPreview): string[] {
  if (!isSome(grams)) {
    return [];
  }

  const plates =
    prints === 1
      ? 'one plate that hasn’t started'
      : `${SMALL_NUMBERS[prints] ?? prints} plates that haven’t started`;

  return [`${reserved(grams)} for ${plates} becomes free.`];
}

function keptSentences({ kept, kept_g: grams }: StopPreview): string[] {
  if (kept.length === 0) {
    return [];
  }

  if (isSome(grams)) {
    const until = kept.length === 1 ? 'it with its grams' : 'them with their grams';

    return [`${reserved(grams)} stays reserved for ${names(kept)} until you confirm ${until}.`];
  }

  const printing = kept.filter((print) => print.is_printing);
  const waiting = kept.filter((print) => !print.is_printing);
  const sentences: string[] = [];

  if (printing.length > 0) {
    sentences.push(`${names(printing)} ${printing.length === 1 ? 'goes' : 'go'} on printing.`);
  }

  if (waiting.length > 0) {
    const stays = waiting.length === 1 ? 'stays' : 'stay';

    sentences.push(`${names(waiting)} ${stays} in “Prints to confirm”.`);
  }

  return sentences;
}

function names(prints: StopPreview['kept']): string {
  const all = prints.map((print) => print.plate_name ?? 'a print without a name');
  const last = all.pop() ?? '';

  return all.length > 0 ? `${all.join(', ')} and ${last}` : last;
}

function isSome(grams: string): boolean {
  return Number(grams) > 0;
}

function reserved(grams: string): string {
  return formatGramsAmount(grams, 'reserved') ?? '';
}

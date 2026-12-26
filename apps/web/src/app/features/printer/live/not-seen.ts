/** The "Not seen" fact of an ended print: every gap by name, and an end that nobody saw. */
import type { PrintData, StretchData } from './page-types';
import type { HeadlineState } from './print-headline';
import { clockTime } from './words';

const GAP_WORDS: Partial<Record<StretchData['kind'], string>> = {
  status_gap: 'status',
  camera_gap: 'camera',
  not_watched: 'nothing',
};

const END_WORDS: Partial<Record<HeadlineState, string>> = {
  failed: 'The failure happened',
  cancelled: 'The print was cancelled',
  finished: 'The print finished',
};

function joined(parts: readonly string[]): string {
  return parts.length < 2
    ? parts.join('')
    : `${parts.slice(0, -1).join(', ')}, and ${parts[parts.length - 1]}`;
}

export function notSeenText(
  print: PrintData,
  state: HeadlineState,
  stretches: readonly StretchData[],
): string | null {
  const parts = stretches.flatMap((stretch) => {
    const word = GAP_WORDS[stretch.kind];

    if (!word) {
      return [];
    }

    const until = stretch.ended_at === null ? '' : ` to ${clockTime(stretch.ended_at)}`;

    return [`${word} from ${clockTime(stretch.began_at)}${until}`];
  });

  if (!print.end_seen && print.ended_after !== null && print.ended_by !== null) {
    const last = `nothing from ${clockTime(print.ended_after)} to ${clockTime(print.ended_by)}`;
    const isNamed = stretches.some(
      (stretch) => GAP_WORDS[stretch.kind] && stretch.began_at === print.ended_after,
    );

    if (!isNamed) {
      parts.push(last);
    }
  }

  const sentences: string[] = [];

  if (parts.length > 0) {
    const list = joined(parts);

    sentences.push(`${list[0].toUpperCase()}${list.slice(1)}.`);
  }

  const happened = END_WORDS[state];

  if (!print.end_seen && happened && print.ended_by !== null) {
    sentences.push(`${happened} before ${clockTime(print.ended_by)}, the exact time is unknown.`);
  }

  return sentences.join(' ') || null;
}

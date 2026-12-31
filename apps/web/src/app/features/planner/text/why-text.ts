/**
 * The fixed sentences about why a plan differs (docs/design/D5.md, "Written sentences"). The server
 * fills most of them; these are the ones the app puts together. Of the causes only the pin has its
 * words in the spec.
 */
import { formatDuration } from '../../../core/format/duration';

export type AfterMove = 'others_move_up' | 'others_move_back';

const AFTER_MOVE: Record<AfterMove, string> = {
  others_move_up: 'The others move up around it.',
  others_move_back: 'The others move back.',
};

export function afterMoveText(move: AfterMove): string {
  return AFTER_MOVE[move];
}

/** `"Frame takes the Friday morning slot. Lower panel had it and now goes last."` */
export function pinText(pin: {
  plate: string;
  slot: string;
  displaced: string;
  nowPlace: number | 'last';
}): string {
  const now = pin.nowPlace === 'last' ? 'last' : `to place ${pin.nowPlace}`;

  return `${pin.plate} takes the ${pin.slot} slot. ${pin.displaced} had it and now goes ${now}.`;
}

/**
 * The headline of a comparison. `laterSeconds` is how much later the new plan is off the bed,
 * negative when earlier; null when one of the two ends is unknown, and then nothing is claimed.
 */
export function compareHeadline(laterSeconds: number | null, moreVisits: number): string | null {
  if (laterSeconds === null) {
    return null;
  }

  if (laterSeconds === 0 && moreVisits === 0) {
    return 'Same end, other spools';
  }

  const apart = formatDuration(Math.abs(laterSeconds));
  const end =
    laterSeconds === 0 ? 'at the same time' : `${apart} ${laterSeconds < 0 ? 'earlier' : 'later'}`;

  if (moreVisits === 0) {
    return `Off the bed ${end}`;
  }

  const count = Math.abs(moreVisits);
  const visits = `${count === 1 ? 'one visit' : `${count} visits`} ${moreVisits < 0 ? 'fewer' : 'more'}`;

  return `Off the bed ${end}, ${visits}`;
}

export type VersionCause =
  | { code: 'first_plan' }
  | { code: 'added'; name: string }
  | { code: 'pinned'; plate: string; place: number }
  | { code: 'left_out'; plate: string }
  | { code: 'failed'; plate: string }
  | { code: 'weighed'; spool: string }
  | { code: 'estimate'; plate: string }
  | { code: 'again' };

type Titles = {
  [Code in VersionCause['code']]: (cause: Extract<VersionCause, { code: Code }>) => string;
};

const TITLES: Titles = {
  first_plan: () => 'First plan',
  added: ({ name }) => `Add ${name}`,
  pinned: ({ plate, place }) => `${plate} pinned to place ${place}`,
  left_out: ({ plate }) => `${plate} left out`,
  failed: ({ plate }) => `After ${plate} failed`,
  weighed: ({ spool }) => `New weight for ${spool}`,
  estimate: ({ plate }) => `New estimate for ${plate}`,
  again: () => 'Calculated again',
};

/** The title of a version is its first cause, with how many more there are. */
export function versionTitle(causes: readonly VersionCause[]): string {
  const [first = { code: 'again' } as const, ...more] = causes;
  const title = (TITLES[first.code] as (cause: VersionCause) => string)(first);

  return more.length > 0 ? `${title}, and ${more.length} more` : title;
}

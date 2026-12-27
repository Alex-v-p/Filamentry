/**
 * What a tile last knew, with the time each part of it arrived. Without the server only what is as
 * new as the age the banner gives may still be said; anything older would pass for that age.
 */
import type { ModelFacts } from './library-types';

const FACT_PARTS = ['prints', 'plan', 'pieces', 'filament', 'files'] as const;

type FactPart = (typeof FACT_PARTS)[number];

export interface KeptTile {
  facts: ModelFacts;

  /** In milliseconds since 1970. */
  arrivedAt: Record<FactPart, number>;
}

/**
 * A tile asks again every 30 s, so its facts can be that much older than the last answer of
 * anything, plus the time their own answer took.
 */
export const OLDER_THAN_THE_BANNER_MS = 40_000;

/** A part that didn't load this time keeps what it said before, with the time it said it. */
export function withAnswer(
  earlier: KeptTile | undefined,
  answer: ModelFacts,
  arrivedMs: number,
): KeptTile {
  const facts = { ...answer };
  const arrivedAt = {} as KeptTile['arrivedAt'];

  for (const part of FACT_PARTS) {
    if (earlier && answer[part].state !== 'ready' && earlier.facts[part]?.state === 'ready') {
      Object.assign(facts, { [part]: earlier.facts[part] });
      arrivedAt[part] = earlier.arrivedAt[part];
    } else {
      arrivedAt[part] = arrivedMs;
    }
  }

  return { facts, arrivedAt };
}

/**
 * Whether a part says that something is going on, which may have ended since. One that says nothing
 * of the kind leaves the tile to the model's own standing, as old as the list itself.
 */
function saysSomethingPassing(facts: ModelFacts, part: FactPart): boolean {
  // A copy that was kept before a part existed doesn't have it.
  if (facts[part]?.state !== 'ready') {
    return true;
  }

  switch (part) {
    case 'prints':
      return !!facts.prints.value?.running || !!facts.prints.value?.to_confirm;
    case 'plan':
      return !!facts.plan.value;
    case 'pieces':
      return !!facts.pieces.value;
    case 'files':
      return !!facts.files.value?.folder_offline_since || !!facts.files.value?.is_being_added;
    default:
      return true;
  }
}

/**
 * The facts that are as new as `bannerMs`, the age on screen. An older part is unknown, unless it
 * says nothing that could have passed: else any later answer, such as that of another page, would
 * turn every tile into "Status unknown".
 */
export function factsAsOf(kept: KeptTile, bannerMs: number): ModelFacts {
  const facts = { ...kept.facts };

  for (const part of FACT_PARTS) {
    const isOld = kept.arrivedAt[part] < bannerMs - OLDER_THAN_THE_BANNER_MS;

    if (isOld && saysSomethingPassing(kept.facts, part)) {
      Object.assign(facts, { [part]: { state: 'unavailable', value: null } });
    }
  }

  return facts;
}

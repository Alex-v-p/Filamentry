/**
 * What a tile last knew, with the time each part of it arrived. Without the server only what is as
 * new as the age the banner gives may still be said; anything older would pass for that age.
 */
import type { ModelFacts } from './library-types';

const FACT_PARTS = ['prints', 'plan', 'filament', 'files'] as const;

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
    if (earlier && answer[part].state !== 'ready' && earlier.facts[part].state === 'ready') {
      Object.assign(facts, { [part]: earlier.facts[part] });
      arrivedAt[part] = earlier.arrivedAt[part];
    } else {
      arrivedAt[part] = arrivedMs;
    }
  }

  return { facts, arrivedAt };
}

/** The facts that are as new as `bannerMs`, the age on screen. The other parts are unknown. */
export function factsAsOf(kept: KeptTile, bannerMs: number): ModelFacts {
  const facts = { ...kept.facts };

  for (const part of FACT_PARTS) {
    if (kept.arrivedAt[part] < bannerMs - OLDER_THAN_THE_BANNER_MS) {
      Object.assign(facts, { [part]: { state: 'unavailable', value: null } });
    }
  }

  return facts;
}

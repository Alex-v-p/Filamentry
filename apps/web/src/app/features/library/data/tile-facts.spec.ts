import { facts } from './library-testing';
import type { ModelFacts } from './library-types';
import { factsAsOf, withAnswer } from './tile-facts';

/** Facts that arrived long before the age that the banner gives. */
function old(groups: Parameters<typeof facts>[0]): ModelFacts {
  const state = facts(groups);

  if (state.state !== 'ready') {
    throw new Error('No facts');
  }

  return factsAsOf(withAnswer(undefined, state.facts, 0), 3_600_000);
}

describe('facts older than the age on screen', () => {
  it('forget what may have passed since', () => {
    expect(old({ running: 40 }).prints.state).toBe('unavailable');
    expect(old({ beingAdded: true }).files.state).toBe('unavailable');
  });

  it('keep saying that nothing was going on', () => {
    const quiet = old({});

    expect([quiet.prints.state, quiet.plan.state, quiet.files.state]).toEqual([
      'ready',
      'ready',
      'ready',
    ]);
  });
});

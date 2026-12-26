import { amount } from '../text/test-amounts';
import { shareBar } from './share-parts';
import { hold, spoolData } from './test-spool';

/** Black A of C2: 192 g with plates of 27 g and 147 g reserved for it. */
const BLACK_A = amount({
  net_g: '192.00',
  reserved_g: '174',
  listed_g: '174',
  free_g: '18',
  expected_left_g: '37.32',
  estimated_use_g: '154.68',
  extra_held_g: '19.32',
});

function bar(changes: Parameters<typeof amount>[0] = {}) {
  return shareBar(spoolData({ amount: { ...BLACK_A, ...changes }, holds: [hold()] }).page);
}

describe('the share bar of a spool', () => {
  it('splits the grams into what the plates use, the extra and what is free', () => {
    const parts = bar()!.parts.map((part) => [part.kind, part.width]);

    expect(parts).toEqual([
      ['use', 154680],
      ['extra', 19320],
      ['free', 18000],
    ]);
    expect(bar()!.sentence).toContain('about 37 g');
  });

  it('has no free part and no sentence when the spool is short', () => {
    const short = bar({ net_g: '160', free_g: '0', short_g: '14' })!;

    expect(short.parts.map((part) => part.kind)).toEqual(['use', 'extra']);
    expect(short.sentence).toBeNull();
  });

  it('is left out while what is free can’t be told, and without a reservation', () => {
    expect(bar({ free_unknown_until: 'print_ends' })).toBeNull();
    expect(bar({ reserved_g: '0' })).toBeNull();
  });
});

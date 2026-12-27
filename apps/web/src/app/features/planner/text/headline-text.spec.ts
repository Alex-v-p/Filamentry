import type { HeadlineView } from '../data/page-types';
import { headlineWords } from './headline-text';

const headline = (code: HeadlineView['code'], more: Partial<HeadlineView> = {}): HeadlineView => ({
  code,
  at: '2026-01-15T18:01:00Z',
  is_tentative: false,
  starts: { name: 'Clip tests' } as HeadlineView['starts'],
  takes_off: null,
  latest_arrival_at: '2026-01-15T19:16:00Z',
  be_on_time: false,
  risky_plate: null,
  ...more,
});

describe('headlineWords', () => {
  it('says when to be back, what to do and how late is still fine', () => {
    expect(headlineWords(headline('be_back_today'), 'the label')).toEqual({
      title: 'Be back at 19:01',
      sentences: [
        'Take off the label and start Clip tests from OrcaSlicer.',
        'Up to 1 h 15 min later changes nothing.',
      ],
    });
  });

  it('names the day when it is not today, and says about for a tentative time', () => {
    const words = headlineWords(headline('be_back_later', { is_tentative: true }), null);

    expect(words.title).toBe('Be back Thu at about 19:01');
  });

  it.each([
    ['start_now', 'Start Clip tests now'],
    ['check_bed', 'Check that the bed is empty'],
    ['take_it_off', 'You can take it off now'],
    ['add_slice', 'Add the new slice of Clip tests'],
    ['no_clock_times', 'No clock times until this print ends'],
    ['all_printed', 'All plates are printed'],
  ] as const)('has a title for %s', (code, title) => {
    expect(headlineWords(headline(code), null).title).toBe(title);
  });
});

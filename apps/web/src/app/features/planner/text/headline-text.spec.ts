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

  it('names the print to remove and the next plate to start in OrcaSlicer', () => {
    const words = headlineWords(headline('take_it_off'), 'Test clip');

    expect(words).toEqual({
      title: 'Take off Test clip, then start Clip tests from OrcaSlicer',
      sentences: ['Up to 1 h 15 min later changes nothing.'],
    });
  });

  it('names just the print to remove when there is no next plate', () => {
    const takes_off = { name: 'Test clip' } as HeadlineView['takes_off'];
    const words = headlineWords(headline('take_it_off', { starts: null, takes_off }), null);

    expect(words.title).toBe('Take off Test clip');
    expect(headlineWords(headline('all_printed', { starts: null }), null).title).toBe(
      'Scheduled plates finished',
    );
  });

  it('names a finished print outside the plan when nothing is running', () => {
    const words = headlineWords(
      headline('take_it_off', { takes_off_name: 'Two-tone label' }),
      null,
    );

    expect(words.title).toBe('Take off Two-tone label, then start Clip tests from OrcaSlicer');
  });

  it('calls an unnamed planned print the print on the bed', () => {
    const takes_off = { name: null, number: null } as HeadlineView['takes_off'];

    expect(headlineWords(headline('take_it_off', { takes_off, starts: null }), null).title).toBe(
      'Take off the print on the bed',
    );
  });

  it.each(['start_now', 'check_bed', 'be_back_today', 'be_back_later'] as const)(
    'makes the fit check explicit with %s',
    (code) => {
      const words = headlineWords(headline(code), 'Test clip', true);

      expect(words.sentences).toContain(
        'Check the fit before starting Clip tests from OrcaSlicer.',
      );
      expect(words.title).not.toContain('Start Clip tests now');
      expect(words.sentences.join(' ')).not.toContain('start Clip tests');
    },
  );

  it.each([
    ['start_now', 'Start Clip tests now'],
    ['check_bed', 'Check that the bed is empty'],
    ['add_slice', 'Add the new slice of Clip tests'],
    ['no_clock_times', 'No clock times until this print ends'],
    ['all_printed', 'Scheduled plates finished'],
  ] as const)('has a title for %s', (code, title) => {
    expect(headlineWords(headline(code), null).title).toBe(title);
  });
});

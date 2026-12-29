import { acceptedText } from './page-text';

it('calls an acceptance yesterday when the planner has passed midnight before the browser', () => {
  const browser = vi.spyOn(Date, 'now').mockReturnValue(Date.parse('2026-01-15T22:58:00Z'));

  try {
    expect(acceptedText('2026-01-15T21:40:00Z', '2026-01-15T23:02:00Z')).toBe(
      'Plan accepted yesterday, 22:40',
    );
  } finally {
    browser.mockRestore();
  }
});

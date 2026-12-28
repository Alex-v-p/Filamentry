import { keepWords, savedBlock, settingsBlock, type SavedPrint } from './detection-words';

const print = (changes: Partial<SavedPrint>): SavedPrint => ({
  id: 'print',
  state: 'ended',
  attempt_id: 'attempt',
  name: 'Rear sleeve',
  max_bytes: 100_000_000,
  last_day: '2026-01-31',
  started_at: null,
  ended_at: null,
  pictures: 874,
  size_bytes: 44_000_000,
  in_trial: 0,
  ...changes,
});

describe('the words of Camera detection', () => {
  it('puts a reason in the place of the settings only when nothing can be turned on', () => {
    expect(settingsBlock(null)).toBeNull();
    expect(settingsBlock('trial_needed')).toBeNull();
    expect(settingsBlock('ai_off')?.heading).toBe('Camera detection needs AI');
    expect(settingsBlock('no_camera')?.heading).toBe('This printer has no camera');
  });

  it('says what happened to a saved print', () => {
    expect(savedBlock(print({ state: 'waiting' }))).toBeNull();
    expect(savedBlock(print({}))?.heading).toBe('874 pictures of Rear sleeve');
    expect(savedBlock(print({ state: 'limit' }))?.heading).toBe('Stopped at 100 MB');
    expect(savedBlock(print({ state: 'saving' }))?.isSaving).toBe(true);
  });

  it('says how long pictures with an alert stay', () => {
    expect(keepWords(604_800)).toBe('Up to 10 per alert, kept for 7 days.');
    expect(keepWords(null)).toBe('Up to 10 per alert, kept until you delete them.');
  });
});

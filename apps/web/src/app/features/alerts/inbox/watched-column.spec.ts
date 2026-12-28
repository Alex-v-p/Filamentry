import type { Watched } from '../data/alert-types';
import { kindsWords } from '../text/alert-text';
import { detectionWords } from './watched-column';

const watched = (changes: Partial<Watched> = {}): Watched => ({
  printer: { state: 'printing', since: null, paused_until: null },
  camera: { has_camera: true, is_fresh: true, last_picture_at: null },
  detection: { is_on: true, blocked_by: null, attempt_id: 'print' },
  kinds: 9,
  muted: [],
  ...changes,
});

describe('what is watched', () => {
  it('leaves a running print to its coverage', () => {
    expect(detectionWords(watched())).toBeNull();
  });

  it('says why nothing is checked', () => {
    const off = { is_on: false, blocked_by: null, attempt_id: null };

    expect(detectionWords(watched({ printer: null }))?.title).toBe('No printer connected');
    expect(detectionWords(watched({ detection: off }))?.title).toBe(
      'Not checked, detection is off',
    );
    expect(detectionWords(watched({ detection: { ...off, blocked_by: 'ai_off' } }))?.title).toBe(
      'Not checked, AI is off',
    );
  });

  it('says nothing is printing only when the printer says so', () => {
    const detection = { is_on: true, blocked_by: null, attempt_id: null };
    const titleFor = (state: string) =>
      detectionWords(watched({ detection, printer: { state, since: null, paused_until: null } }))
        ?.title;

    expect(titleFor('idle')).toBe('Nothing is printing');
    expect(titleFor('status_unknown')).toBe('Detection is on');
    expect(titleFor('watching_paused')).toBe('Not checked, you paused watching');
  });

  it('says when detection needs AI before looking at print coverage', () => {
    const detection = { is_on: false, blocked_by: 'not_set_up' as const, attempt_id: 'print' };

    expect(detectionWords(watched({ detection }))?.title).toBe('Needs AI');
  });

  it.each([
    { blockedBy: 'ai_off', reason: 'Needs AI, which is off.' },
    { blockedBy: 'no_camera', reason: 'This printer has no camera.' },
    { blockedBy: null, reason: 'Possible problem on camera needs detection, which is off.' },
  ] as const)('explains why the camera kind is off ($blockedBy)', ({ blockedBy, reason }) => {
    const detection = { is_on: false, blocked_by: blockedBy, attempt_id: null };

    expect(kindsWords(watched({ detection }))).toEqual({
      title: '8 of 9 kinds are on',
      lines: [reason],
    });
  });

  it('counts the kinds that are on', () => {
    const muted = [{ kind: 'camera', until: null, until_attempt_id: null }] as const;

    expect(kindsWords(watched()).title).toBe('All 9 kinds are on.');
    expect(kindsWords(watched({ muted: [...muted] }))).toEqual({
      title: '8 of 9 kinds are on',
      lines: ['“Camera lost or back” is muted until you turn it on.'],
    });
  });
});

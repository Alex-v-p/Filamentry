import { guideSteps } from './guide-steps';

describe('the steps to restore', () => {
  it('ask for a choice in place of the command while nothing is chosen', () => {
    const steps = guideSteps('restore', null);

    expect(steps.map((step) => step.text)).toContain('Choose a backup above to see the command.');
    expect(steps.some((step) => step.command?.includes('restore'))).toBe(false);
  });

  it.each([
    ['yours', 'Sign in with the password you had then. Previews are made again by themselves.'],
    [
      'before_restore',
      'Sign in with the password you had then. Previews are made again by themselves.',
    ],
    [
      'other_data',
      'Sign in with the password of that data. Previews are made again by themselves.',
    ],
  ] as const)('end with the password that belongs to the choice: %s', (whose, text) => {
    const steps = guideSteps('restore', { name: '2026-01-15-0300', whose });

    expect(steps[3].text).toBe(text);
    expect(steps[2].command).toBe('./scripts/restore 2026-01-15-0300');
  });
});

describe('the steps for a new or broken server', () => {
  it('end with stopping the old one, which can’t be told apart from this one', () => {
    expect(guideSteps('new-server', null).at(-1)!.text).toBe(
      'Stop using the old server once this one works. Two servers that go on with the same data ' +
        'can’t be told apart.',
    );
  });
});

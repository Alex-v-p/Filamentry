import { guideSteps } from './guide-steps';

describe('the steps to restore', () => {
  it('ask for a choice in place of the command while nothing is chosen', () => {
    const steps = guideSteps('restore', null);

    expect(steps.map((step) => step.text)).toContain('Choose a backup above to see the command.');
    expect(steps.some((step) => step.command?.includes('restore'))).toBe(false);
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

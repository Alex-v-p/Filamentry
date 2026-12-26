import { guideSteps } from './guide-steps';

describe('the steps for a new or broken server', () => {
  it('end with stopping the old one, which can’t be told apart from this one', () => {
    expect(guideSteps('new-server', null).at(-1)!.text).toBe(
      'Stop using the old server once this one works. Two servers that go on with the same data ' +
        'can’t be told apart.',
    );
  });
});

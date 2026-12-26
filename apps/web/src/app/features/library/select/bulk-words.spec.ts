import { doneText, partlyTitle, retryable, stateWord } from './bulk-words';

describe('a change that only partly worked', () => {
  it('says that a star was taken away, not given', () => {
    const action = { kind: 'favourite', favourite: false } as const;

    expect(partlyTitle(action, 2, 3)).toContain('lost the star');
    expect(stateWord(action, true)).toBe('Star removed');
  });

  it('says that a tag was taken off, not put on', () => {
    const action = { kind: 'tags', added: [], removed: ['workshop'] } as const;

    expect(partlyTitle(action, 2, 3)).toContain('lost the tag');
    expect(stateWord(action, true)).toBe('Tag taken off');
  });

  it('doesn’t call adding to two collections a change', () => {
    const action = { kind: 'collections', added: ['Workshop', 'Garden'], removed: [] } as const;

    expect(doneText(action, 3)).toContain('added to 2 collections');
  });

  it('offers no second try for a model that is in the plan', () => {
    const planned = { code: 'planned', detail: 'It’s in your plan. Take it out first.' };

    expect(retryable([{ id: 'comb', name: 'Comb', state: 'refused', problem: planned }])).toEqual(
      [],
    );
  });
});

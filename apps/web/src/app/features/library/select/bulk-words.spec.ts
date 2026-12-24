import { partlyTitle, stateWord } from './bulk-words';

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
});

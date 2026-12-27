import { Folder, foldersLine } from './summaries';

const folder = (state: Folder['state']) => ({ state }) as Folder;

describe('the short line about watched folders', () => {
  it('counts the folders and names those that are offline', () => {
    expect(foldersLine([])).toBe('No watched folder');
    expect(foldersLine([folder('available')])).toBe('1 folder');
    expect(foldersLine([folder('available'), folder('paused')])).toBe('2 folders');
    expect(foldersLine([folder('offline')])).toBe('1 folder offline');
    expect(foldersLine([folder('offline'), folder('paused')])).toBe('1 folder offline');
  });
});

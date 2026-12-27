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

  it('counts a folder that lost its files, or a share inside it, as offline', () => {
    expect(foldersLine([folder('empty')])).toBe('1 folder offline');
    expect(foldersLine([folder('part_offline'), folder('available')])).toBe('1 folder offline');
    expect(foldersLine([folder('offline'), folder('empty'), folder('part_offline')])).toBe(
      '3 folders offline',
    );
  });
});

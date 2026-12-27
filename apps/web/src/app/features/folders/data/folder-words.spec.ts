import type { Folder, FolderQuestion } from './folder-types';
import { folderStatus, questionWords } from './folder-words';

const folder = { name: 'Model share' } as Folder;

function question(changes: Partial<FolderQuestion>): FolderQuestion {
  return { id: 'q', kind: 'empty', subfolder: null, last_good_check_at: null, ...changes };
}

describe('words of watched folders', () => {
  it('says that nothing was removed when a folder is away or looks empty', () => {
    expect(questionWords(folder, question({ kind: 'empty' })).body).toContain(
      'Nothing was removed',
    );
    expect(questionWords(folder, question({ kind: 'unreachable' })).body).toContain(
      'Nothing was removed',
    );
    expect(questionWords(folder, question({ kind: 'unreachable' })).yes).toBeNull();
  });

  it('names the folder inside that the question is about', () => {
    const words = questionWords(folder, question({ kind: 'gone', subfolder: 'shares/nas' }));

    expect(words.heading).toBe('shares/nas isn’t there any more');
    expect(words.yes?.answer).toBe('gone_for_good');
  });

  it('never calls an offline folder watched', () => {
    expect(folderStatus('offline').kind).toBe('warn');
  });
});

import type { ImportRow } from '../../add/data/import-types';
import { canTick, needsYou, sourceWords } from './list-words';

function row(changes: Partial<ImportRow>): ImportRow {
  return { status: 'ready', folder_id: null, device: null, ...changes } as ImportRow;
}

describe('rows of All imports', () => {
  it('can’t tick a file that is being checked', () => {
    expect(canTick(row({ status: 'checking' }))).toBe(false);
    expect(canTick(row({ status: 'waiting' }))).toBe(false);
    expect(canTick(row({ status: 'added' }))).toBe(true);
  });

  it('reviews only the files that need the owner', () => {
    expect(needsYou(row({ status: 'question' }))).toBe(true);
    expect(needsYou(row({ status: 'added' }))).toBe(false);
    expect(needsYou(row({ status: 'turned_down' }))).toBe(false);
  });

  it('says where a file came from', () => {
    expect(sourceWords(row({ folder_id: 'f', device: null }))).toBe('From a watched folder');
    expect(sourceWords(row({ device: 'phone' }))).toBe('From a phone');
    expect(sourceWords(row({}))).toBe('');
  });
});

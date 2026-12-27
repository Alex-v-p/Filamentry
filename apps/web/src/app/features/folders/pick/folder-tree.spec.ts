import type { TreeEntry } from '../data/folder-types';
import { isInside, moveFor, visibleRows, watchedBelow } from './folder-tree';

function entry(path: string, hasSubfolders = false): TreeEntry {
  return {
    path,
    name: path.split('/').at(-1)!,
    readable_files: 1,
    has_subfolders: hasSubfolders,
    is_watched: false,
  };
}

const children = new Map([
  ['', [entry('a', true), entry('b')]],
  ['a', [entry('a/c')]],
]);

describe('folder tree', () => {
  it('shows what is inside an open folder only', () => {
    expect(visibleRows(children, new Set()).map((row) => row.entry.path)).toEqual(['a', 'b']);
    expect(visibleRows(children, new Set(['a'])).map((row) => row.entry.path)).toEqual([
      'a',
      'a/c',
      'b',
    ]);
  });

  it('works with the arrow keys and Enter', () => {
    const closed = visibleRows(children, new Set());
    const open = visibleRows(children, new Set(['a']));

    expect(moveFor('ArrowRight', closed, 0)).toEqual({ kind: 'open', path: 'a' });
    expect(moveFor('ArrowLeft', open, 0)).toEqual({ kind: 'close', path: 'a' });
    expect(moveFor('ArrowLeft', open, 1)).toEqual({ kind: 'focus', index: 0 });
    expect(moveFor('ArrowDown', open, 2)).toEqual({ kind: 'focus', index: 2 });
    expect(moveFor('Enter', open, 1)).toEqual({ kind: 'choose', path: 'a/c' });
  });

  it('knows what lies inside or around a watched folder', () => {
    expect(isInside('a/c', ['a'])).toBe(true);
    expect(isInside('ab', ['a'])).toBe(false);
    expect(watchedBelow('a', ['a/c', 'b'])).toEqual(['a/c']);
  });
});

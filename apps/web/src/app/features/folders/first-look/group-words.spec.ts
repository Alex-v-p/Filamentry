import type { FileRole } from '../data/folder-types';
import type { Group } from '../data/folder-types';
import { changeFile, type FileChoice, fileChoices, groupChoice, leaveAllOut } from './group-words';

const group: Group = {
  key: 'k',
  name: 'Hook',
  standing: 'needs_you',
  reasons: [],
  is_ticked: false,
  files: [
    {
      path: 'hooks/hook.stl',
      file_name: 'hook.stl',
      size_bytes: 1,
      role: 'part',
      roles: ['part', 'leave_out'],
      part_name: 'Hook',
      revision_number: 2,
      same_as: null,
    },
  ],
};

describe('choices about a group', () => {
  it('sends a part name for a part, and no revision number', () => {
    expect(groupChoice(group, '', fileChoices(group), '')).toEqual({
      key: 'k',
      name: 'Hook',
      join_with: undefined,
      files: [{ path: 'hooks/hook.stl', role: 'part', part_name: 'Hook', revision_number: null }],
    });
  });

  it('leaves every file out', () => {
    expect(leaveAllOut(group).files).toEqual([{ path: 'hooks/hook.stl', role: 'leave_out' }]);
  });
});

describe('changeFile', () => {
  const file = (path: string, role: FileRole, partName = 'Knob'): FileChoice => ({
    path,
    fileName: path,
    role,
    roles: [],
    partName,
    revisionNumber: null,
  });

  it('leaves the revision in use of another part', () => {
    const files = [file('a', 'revision'), file('b', 'revision_in_use', 'Lid')];

    expect(changeFile(files, 0, { role: 'revision_in_use' })[1].role).toBe('revision_in_use');
  });
});

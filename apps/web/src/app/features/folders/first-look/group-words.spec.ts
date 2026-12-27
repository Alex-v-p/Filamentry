import type { Group } from '../data/folder-types';
import { fileChoices, groupChoice, leaveAllOut } from './group-words';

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
      files: [
        { path: 'hooks/hook.stl', role: 'part', part_name: 'Hook', revision_number: null },
      ],
    });
  });

  it('leaves every file out', () => {
    expect(leaveAllOut(group).files).toEqual([{ path: 'hooks/hook.stl', role: 'leave_out' }]);
  });
});

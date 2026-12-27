/** What the choices of "What are these files?" send. */
import type { FileRole, Group, GroupChoice } from '../data/folder-types';

export interface FileChoice {
  path: string;
  fileName: string;
  role: FileRole;
  roles: FileRole[];
  partName: string;
  revisionNumber: number | null;
}

export function fileChoices(group: Group): FileChoice[] {
  return group.files.map((file) => ({
    path: file.path,
    fileName: file.file_name,
    role: file.role,
    roles: file.roles,
    partName: file.part_name ?? '',
    revisionNumber: file.revision_number,
  }));
}

export function needsPartName(role: FileRole): boolean {
  return role === 'part' || role === 'revision' || role === 'revision_in_use';
}

export function groupChoice(
  group: Group,
  name: string,
  files: readonly FileChoice[],
  joinWith: string,
): GroupChoice {
  return {
    key: group.key,
    name: name.trim() || group.name,
    join_with: joinWith || undefined,
    files: files.map((file) => ({
      path: file.path,
      role: file.role,
      part_name: needsPartName(file.role) ? file.partName.trim() || null : null,
      revision_number:
        file.role === 'revision' || file.role === 'revision_in_use' ? file.revisionNumber : null,
    })),
  };
}

export function leaveAllOut(group: Group): GroupChoice {
  return {
    key: group.key,
    is_ticked: false,
    files: group.files.map((file) => ({ path: file.path, role: 'leave_out' as const })),
  };
}

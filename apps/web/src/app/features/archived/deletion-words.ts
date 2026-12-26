/** What "Delete for good" removes and keeps, exactly as the server lists it (board G70). */
import type { components } from '../../core/api/generated/api';
import { bytesText } from '../models/viewer/view-text';

export type DeletionPreview = components['schemas']['DeletionPreview'];

/** Files listed by name; the rest is counted. */
const MOST_FILES = 5;

export function deletedLines(preview: DeletionPreview): string[] {
  const tags = preview.tags === 1 ? '1 tag' : `${preview.tags} tags`;
  const files = preview.files_deleted;
  const listed = files
    .slice(0, MOST_FILES)
    .map((file) => `${file.name}, ${bytesText(file.size_bytes)}`);
  const more = files.length - listed.length;

  return [
    preview.tags > 0 ? `The model, its notes and ${tags}` : 'The model and its notes',
    'Its preview pictures',
    ...listed,
    ...(more > 0 ? [`and ${more} more`] : []),
  ];
}

export function keptLines(preview: DeletionPreview): string[] {
  const kept = preview.files_kept.map(({ name, used_by }) => {
    if (used_by.length === 0) {
      return `${name}, because it is still used`;
    }

    const verb = used_by.length === 1 ? 'uses' : 'use';

    return `${name}, because ${used_by.join(' and ')} ${verb} it too`;
  });
  const prints =
    preview.prints === 1
      ? ['Its print in the print history', 'The filament that print used']
      : [`Its ${preview.prints} prints in the print history`, 'The filament those prints used'];

  return [...kept, ...(preview.prints > 0 ? prints : []), 'Files in your own folders'];
}

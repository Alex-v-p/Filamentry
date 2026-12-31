/** What a photo of a print may be. The server checks the same again. */

import { HEIC_FILE_TYPES, PREFERRED_PHOTO_TYPES } from '../../pictures/photo-types';

const MEGABYTE = 1024 * 1024;

const MAX_PHOTO_BYTES = 25 * MEGABYTE;

/** Keep the phone's compatible photo choice available. */
export const PHOTO_TYPES = PREFERRED_PHOTO_TYPES;

const HEIC_TYPES = ['image/heic', 'image/heif', 'image/heic-sequence', 'image/heif-sequence'];

export const PHOTO_FILE_TYPES = [PHOTO_TYPES, ...HEIC_TYPES, HEIC_FILE_TYPES].join(',');

const HEIC_NAME = /\.(heic|heif)$/i;

/** What the server would say too, without sending the bytes first. */
export function photoProblem(file: { name: string; size: number; type: string }): string | null {
  if (file.size > MAX_PHOTO_BYTES) {
    return `This photo is ${Math.ceil(file.size / MEGABYTE)} MB. The limit is 25 MB.`;
  }

  if (
    PHOTO_TYPES.split(',').includes(file.type) ||
    HEIC_TYPES.includes(file.type) ||
    HEIC_NAME.test(file.name)
  ) {
    return null;
  }

  return `${file.name} can’t be read. Use a JPG, PNG or HEIC up to 25 MB.`;
}

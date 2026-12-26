/** What a photo of a print may be. The server checks the same again. */

const MEGABYTE = 1024 * 1024;

const MAX_PHOTO_BYTES = 25 * MEGABYTE;

/** The exact list, so that an iPhone offers a JPG instead of HEIC. */
export const PHOTO_TYPES = 'image/jpeg,image/png';

/** What the server would say too, without sending the bytes first. */
export function photoProblem(file: { name: string; size: number; type: string }): string | null {
  if (file.size > MAX_PHOTO_BYTES) {
    return `This photo is ${Math.ceil(file.size / MEGABYTE)} MB. The limit is 25 MB.`;
  }

  return PHOTO_TYPES.split(',').includes(file.type)
    ? null
    : `${file.name} can’t be read. Use a JPG or PNG up to 25 MB.`;
}

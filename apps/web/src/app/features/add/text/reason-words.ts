/**
 * The one table from a reason code to its words: files that are turned down (B25) and files that
 * are kept but not read (docs/design/D3.md). The "All imports" page uses it too.
 */
import { formatFileSize } from '../../../shared/adding/file-size';

export interface Reason {
  /** Nothing is stored. Otherwise the file is kept, but not read. */
  turnedDown: boolean;

  /** A few words, such as for a list: "The file is empty". */
  short: string;

  /** What happened and what the owner can do about it. */
  text: string;
}

export interface ReasonNumbers {
  limit?: number | null;
  measured?: number | null;
}

const KEPT = 'You can still add the file, without a shape.';

function turnedDown(short: string, text: string): Reason {
  return { turnedDown: true, short, text };
}

function notRead(short: string, text: string): Reason {
  return { turnedDown: false, short, text: `${text} ${KEPT}` };
}

const REASONS: Record<string, (numbers: ReasonNumbers) => Reason> = {
  empty_file: () =>
    turnedDown(
      'The file is empty',
      'It has no content at all. Copy it again from where you got it.',
    ),
  file_too_large: ({ limit, measured }) =>
    turnedDown(
      'The file is too big',
      `${measured ? `It is ${formatFileSize(measured)}. ` : ''}The limit is ${limit ? formatFileSize(limit) : 'set where Filamentry is installed'}. Reduce the detail and export it again.`,
    ),
  type_not_accepted: () =>
    turnedDown(
      'A type that isn’t accepted',
      'Filamentry takes .gcode, 3MF and STL, plus photos, PDFs, notes and CAD files to go with a model. The content of a file has to match its name.',
    ),
  cut_off_stl: ({ limit, measured }) =>
    turnedDown(
      'The file is cut off',
      `${limit && measured !== null && measured !== undefined ? `It says it has ${limit.toLocaleString('en')} triangles, but ends after ${measured.toLocaleString('en')}. ` : ''}It wasn’t stored. Download or copy it again.`,
    ),
  incomplete_stl: () =>
    notRead('The file is cut off', 'The end of the file is missing. Download or copy it again.'),
  damaged_mesh: () => notRead('The shape is damaged', 'The shape in it is damaged.'),
  damaged_model: () => notRead('The shape is damaged', 'The shape in it is damaged.'),
  damaged_file: () => notRead('The file is damaged', 'It is damaged. Download or copy it again.'),
  incomplete_archive: () =>
    notRead('The file is damaged', 'The end of the file is missing. Download or copy it again.'),
  external_reference: () =>
    notRead(
      'Needs outside content',
      'It asks for content from outside the file. Filamentry never fetches that. Save a fresh copy from OrcaSlicer.',
    ),
  suspicious_compression: () =>
    notRead(
      'Too complex to read',
      'Its settings are built in a way that could slow Filamentry down. Save it again from OrcaSlicer.',
    ),
  xml_too_large: () =>
    notRead('Too complex to read', 'It is too complex to read. Save it again from OrcaSlicer.'),
  components_too_deep: () =>
    notRead('The file contradicts itself', 'It contradicts itself. Save it again from OrcaSlicer.'),
  missing_part: () =>
    notRead(
      'The file contradicts itself',
      'Something in it is missing. Save it again from OrcaSlicer.',
    ),
  password_protected: () =>
    notRead(
      'Locked with a password',
      'It needs a password. Open it in the program that made it and save it without one.',
    ),
  unsupported_compression: () =>
    notRead('Can’t be opened', 'It is packed in another way. Save it again from OrcaSlicer.'),
  unsupported_file: () =>
    notRead('Can’t be opened', 'Filamentry can’t open this file. Save it again from OrcaSlicer.'),
  too_large_unpacked: ({ limit }) =>
    notRead(
      'Too big to unpack',
      `It is safe, but too big to unpack here${limit ? `: the limit is ${formatFileSize(limit)}` : ''}. Save it again from OrcaSlicer, with fewer or simpler objects.`,
    ),
  too_many_parts: ({ limit }) =>
    notRead(
      'Too many files inside',
      `It is safe, but has too many files inside${limit ? `: the limit is ${limit.toLocaleString('en')}` : ''}. Save it again from OrcaSlicer, with fewer or simpler objects.`,
    ),
  took_too_long: () =>
    notRead(
      'Took too long',
      'It is safe, but it took too long to read here. Simplify the model in OrcaSlicer, or read it again.',
    ),
  out_of_memory: () =>
    notRead(
      'Too heavy to read',
      'It is safe, but too heavy to read here. Simplify the model in OrcaSlicer, or read it again.',
    ),
  reader_crashed: () => notRead('Couldn’t be read', 'Filamentry tried twice.'),
  model_changed: () => ({
    turnedDown: false,
    short: 'Parts need a look',
    text: 'The original is saved. Open the model to review its parts, then read the file again.',
  }),
  unreadable: () => notRead('Couldn’t be read', 'Filamentry tried twice.'),
};

export const KNOWN_REASONS = Object.keys(REASONS);

/** A code this app doesn't know yet still says that nothing was read. */
export function reasonFor(code: string | null | undefined, numbers: ReasonNumbers = {}): Reason {
  const known = code ? REASONS[code] : undefined;

  return known ? known(numbers) : notRead('Couldn’t be read', 'It couldn’t be read.');
}

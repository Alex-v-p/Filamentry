/** From facts to what the 3D view says: the cells of board G8 in docs/design/D2.md. */

import type { MeshLoadState } from '../../../shared/viewer/mesh-load';
import { sizeText } from '../../../shared/viewer/size-text';
import type { MeshInfo } from '../../../shared/viewer/viewer-types';
import type { IconName } from '../../../shared/ui/icon/icons';
import type { FullVersion } from './mesh-choice';
import type { ModelViewSource, ViewAction, ViewShape } from './view-source';
import { bytesText, progressText, shapeCountText, trianglesText } from './view-text';

export type ViewStateCode =
  | 'waiting'
  | 'loading'
  | 'picture_only'
  | 'no_webgl'
  | 'no_shape'
  | 'not_opened'
  | 'too_big'
  | 'unreachable'
  | 'making'
  | 'overdue'
  | 'unreadable'
  | 'light'
  | 'damaged'
  | 'unit_unknown'
  | 'assumed_unit'
  | 'shapes_hidden'
  | 'shown';

/** What the view does itself. */
export type ViewCommand =
  'show_3d' | 'try_again' | 'open_full' | 'show_shapes' | 'show_all' | 'toggle_holes';

export interface ViewButton {
  does: ViewCommand | ViewAction;
  label: string;
  icon?: IconName;
  isQuiet?: boolean;
  /** Only for a button that stays pressed. */
  isPressed?: boolean;
}

/** One thing to say under the view. */
export interface ViewCell {
  code: ViewStateCode;
  /** In the corner of the view. */
  badge?: { icon: IconName; text: string };
  heading?: string;
  text?: string;
  buttons: readonly ViewButton[];
}

export interface ViewDescription {
  /** What stands in the view: the 3D model, the saved picture, or words in the middle. */
  stage: 'model' | 'picture' | 'words';
  /** The words in the middle; `busy` has the ring instead of an icon. */
  words?: { icon: IconName | 'busy'; text: string };
  progress?: { text: string; percent: number | null };
  /** Several things can be true of a shape that is shown. */
  cells: readonly ViewCell[];
}

export interface ViewFacts {
  source: ModelViewSource;
  load: MeshLoadState;
  hasWebGl: boolean;
  isContextLost: boolean;
  isLight: boolean;
  fullVersion: FullVersion;
  info: MeshInfo | null;
  factor: number | null;
  shapes: readonly ViewShape[];
  showsDimensions: boolean;
  showsHoles: boolean;
  offered: readonly ViewAction[];
  /** The time in `standing.since`, as "17:40". */
  unreachableSince: string | null;
}

const PICTURE_ONLY = { icon: 'info', text: 'Picture only' } as const;

const ACTION_BUTTONS: Record<ViewAction, ViewButton> = {
  download: { does: 'download', label: 'Download' },
  add_file: { does: 'add_file', label: 'Add file', isQuiet: true },
  check_again: { does: 'check_again', label: 'Check again', icon: 'reset' },
  read_again: { does: 'read_again', label: 'Read again', isQuiet: true },
  use_mm: { does: 'use_mm', label: 'Millimetres' },
  use_inches: { does: 'use_inches', label: 'Inches' },
};

export function describeView(facts: ViewFacts): ViewDescription {
  return withoutShape(facts) ?? withoutWebGl(facts) ?? whileLoading(facts) ?? shown(facts);
}

/** Nothing can be loaded, whatever the browser can do. */
function withoutShape(facts: ViewFacts): ViewDescription | null {
  const { source, unreachableSince } = facts;
  const { standing } = source;

  switch (standing.kind) {
    case 'readable':
      return null;
    case 'no_shape':
      return { stage: 'words', cells: [{ code: 'no_shape', buttons: [] }] };
    case 'not_opened':
      return inWords('file', source.fileName, {
        code: 'not_opened',
        heading: 'Kept with the model, not opened',
        text: 'For a 3D view, add an STL or 3MF too.',
        buttons: offered(facts, 'download', 'add_file'),
      });
    case 'too_big':
      return inWords('warn', source.fileName, {
        code: 'too_big',
        heading: 'Stored, not read',
        text: tooBigText(standing.unpackedBytes, standing.limitBytes),
        buttons: offered(facts, 'download'),
      });
    case 'unreachable':
      return pictureOr(facts, {
        code: 'unreachable',
        badge: {
          icon: 'nolink',
          text: unreachableSince ? `No access since ${unreachableSince}` : 'No access',
        },
        heading: 'Your files can’t be reached',
        text: source.pictureUrl
          ? 'Nothing was deleted. This is the saved picture, and everything you wrote is still here.'
          : 'Nothing was deleted. Everything you wrote is still here.',
        buttons: offered(facts, 'check_again'),
      });
  }
}

function tooBigText(unpackedBytes: number | null, limitBytes: number | null): string {
  if (unpackedBytes === null || limitBytes === null) {
    return 'The original is kept.';
  }

  return (
    `It is ${bytesText(unpackedBytes)} when unpacked and the limit is ${bytesText(limitBytes)}. ` +
    'The original is kept.'
  );
}

function withoutWebGl(facts: ViewFacts): ViewDescription | null {
  if (facts.hasWebGl) {
    return null;
  }

  return pictureOr(facts, {
    code: 'no_webgl',
    badge: PICTURE_ONLY,
    heading: 'This browser can’t show 3D',
    text: 'Try another browser, or turn on hardware acceleration in its settings.',
    buttons: [],
  });
}

function whileLoading(facts: ViewFacts): ViewDescription | null {
  const { load, source, isContextLost } = facts;

  if (isContextLost) {
    return pictureOr(facts, {
      code: 'picture_only',
      badge: PICTURE_ONLY,
      buttons: [{ does: 'show_3d', label: 'Show in 3D', icon: 'reset' }],
    });
  }

  switch (load.kind) {
    case 'shown':
    case 'shown_light':
      return null;
    case 'idle':
    // The light version follows at once.
    case 'full_failed':
      return { ...pictureOr(facts, { code: 'waiting', buttons: [] }), words: undefined };
    case 'loading':
      return {
        ...pictureOr(facts, { code: 'loading', buttons: [] }),
        words: undefined,
        progress: {
          text: load.loaded
            ? `Loading 3D view, ${progressText(load.loaded, load.total)}`
            : 'Loading 3D view',
          percent: load.total ? Math.min(100, (load.loaded / load.total) * 100) : null,
        },
      };
    case 'stopped':
    case 'failed':
      return pictureOr(facts, {
        code: 'picture_only',
        badge: PICTURE_ONLY,
        heading: 'The 3D view didn’t load',
        text: didNotLoadText(load.kind === 'stopped' || load.isConnection, source),
        buttons: [{ does: 'show_3d', label: 'Show in 3D', icon: 'reset' }],
      });
    case 'making':
      return inWords('busy', 'Making a preview', {
        code: 'making',
        heading: 'Usually ready within a minute',
        text: 'It appears by itself.',
        buttons: [],
      });
    case 'overdue':
      return inWords('warn', source.fileName, {
        code: 'overdue',
        heading: 'The preview couldn’t be made',
        buttons: [{ does: 'try_again', label: 'Try again', icon: 'reset' }],
      });
    case 'unreadable':
      return inWords('warn', source.fileName, {
        code: 'unreadable',
        heading: 'This shape can’t be read',
        text:
          'The shape is too damaged to show. The file is kept as it is. ' +
          'Export it again from your CAD program.',
        buttons: relabelled(offered(facts, 'download', 'read_again')),
      });
  }
}

/** Only a lost connection or Stop says nothing about the file. */
function didNotLoadText(isFileFine: boolean, source: ModelViewSource): string | undefined {
  const sentences = [
    ...(source.pictureUrl ? ['You see the picture instead.'] : []),
    ...(isFileFine ? ['The file itself is fine.'] : []),
  ];

  return sentences.join(' ') || undefined;
}

/** The model is there. What is true of it adds up: a light version can be damaged too. */
function shown(facts: ViewFacts): ViewDescription {
  const cells = [
    lightCell(facts),
    fullBeingMadeCell(facts),
    damagedCell(facts),
    unitCell(facts),
    hiddenCell(facts),
  ].filter((cell) => cell !== null);

  return { stage: 'model', cells: cells.length ? cells : [{ code: 'shown', buttons: [] }] };
}

const LIGHT_VERSION = { icon: 'info', text: 'Light version' } as const;

function lightCell(facts: ViewFacts): ViewCell | null {
  const { source, load, isLight, fullVersion, info, shapes } = facts;

  if (!source.full) {
    // The preview itself says that it left something out, but not how much.
    return info?.simplified ? { code: 'light', badge: LIGHT_VERSION, buttons: [] } : null;
  }

  if (!isLight) {
    return null;
  }

  const { triangles, bytes } = source.full;
  const hasFailed = fullVersion === 'failed';
  const warning = fullVersion === 'heavy' ? ' The full one may freeze this page.' : '';

  return {
    code: 'light',
    badge: LIGHT_VERSION,
    heading: hasFailed ? 'The full version couldn’t be shown' : 'You’re looking at a light version',
    text: hasFailed
      ? 'You see a light version instead.'
      : `${trianglesText(triangles)}, ${bytesText(bytes)}.${warning}`,
    buttons: [
      ...(load.kind === 'shown_light'
        ? []
        : [{ does: 'open_full', label: 'Open the full version' } as const]),
      ...(shapes.length > 1
        ? [
            {
              does: 'show_shapes',
              label: `Show ${shapeCountText(shapes.length)}`,
              icon: 'parts',
              isQuiet: true,
            } as const,
          ]
        : []),
    ],
  };
}

/** The light version is no reason to hide that the full one is on its way. */
function fullBeingMadeCell({ load }: ViewFacts): ViewCell | null {
  // ASSUMPTION(full-being-made): D2 has no words for this, so these are the ones of board G8.13.
  return load.kind === 'shown_light'
    ? {
        code: 'making',
        heading: 'Making a preview',
        text: 'Usually ready within a minute. It appears by itself.',
        buttons: [],
      }
    : null;
}

function damagedCell(facts: ViewFacts): ViewCell | null {
  const { source, info, showsHoles } = facts;

  if (!source.holeCount) {
    return null;
  }

  const holes: ViewButton = {
    does: 'toggle_holes',
    label: 'Show the holes',
    isPressed: showsHoles,
  };

  return {
    code: 'damaged',
    badge: { icon: 'warn', text: 'Damaged' },
    heading: `The surface has ${source.holeCount} ${source.holeCount === 1 ? 'hole' : 'holes'}`,
    text:
      'The size may be wrong. OrcaSlicer can often repair it. ' +
      'Your original file is unchanged.',
    buttons: [
      ...(info?.hasHoleEdges ? [holes] : []),
      ...relabelled(offered(facts, 'download')).map((button) => ({ ...button, isQuiet: true })),
    ],
  };
}

function unitCell(facts: ViewFacts): ViewCell | null {
  const { source, factor, info, showsDimensions } = facts;

  if (factor !== null) {
    return source.isUnitAssumed && showsDimensions
      ? { code: 'assumed_unit', heading: 'Assumed mm', buttons: [] }
      : null;
  }

  const buttons = offered(facts, 'use_mm', 'use_inches').map((button) =>
    button.does === 'use_mm' && info
      ? { ...button, label: `Millimetres, ${sizeText(Object.values(info.size))}` }
      : button,
  );

  return {
    code: 'unit_unknown',
    badge: { icon: 'ruler', text: 'Size unknown' },
    heading: 'The file doesn’t say its unit',
    text: buttons.length ? 'Choose one and the sizes appear, marked as set by you.' : undefined,
    buttons,
  };
}

function hiddenCell({ shapes }: ViewFacts): ViewCell | null {
  const hidden = shapes.filter((shape) => !shape.isShown);

  if (!hidden.length) {
    return null;
  }

  return {
    code: 'shapes_hidden',
    heading:
      hidden.length === 1
        ? `“${hidden[0].name}” is hidden`
        : `${shapeCountText(hidden.length)} are hidden`,
    text: 'Select a shape in the picture to find it in the list. Hiding is only for looking, it changes no file.',
    buttons: [{ does: 'show_all', label: 'Show all' }],
  };
}

function offered({ offered: possible }: ViewFacts, ...wanted: readonly ViewAction[]): ViewButton[] {
  return wanted.filter((action) => possible.includes(action)).map((a) => ACTION_BUTTONS[a]);
}

/** Where the file is damaged, it says that you get the original. */
function relabelled(buttons: readonly ViewButton[]): ViewButton[] {
  return buttons.map((button) =>
    button.does === 'download' ? { ...button, label: 'Download original' } : button,
  );
}

function inWords(icon: IconName | 'busy', text: string, cell: ViewCell): ViewDescription {
  return { stage: 'words', words: { icon, text }, cells: [cell] };
}

/** The saved picture, or the name of the file when there is none. */
function pictureOr({ source }: ViewFacts, cell: ViewCell): ViewDescription {
  return source.pictureUrl
    ? { stage: 'picture', cells: [cell] }
    : inWords('file', source.fileName, cell);
}

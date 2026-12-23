/* The classes of a surface's box, body and buttons, per form (docs/design/D0.md, P2 to P5). */
import { SurfaceForm } from './surface-types';

// `--surface-room` is set by the layout, from the room above or below the control.
export const BOX: Record<SurfaceForm, string> = {
  menu: 'menu max-h-[var(--surface-room,60vh)] w-full overflow-y-auto',
  popover: 'pop flex max-h-[var(--surface-room,60vh)] w-full flex-col gap-4',
  list: 'pop flex max-h-[var(--surface-room,60vh)] w-full flex-col p-1.5',
  dialog: 'dialog max-h-[calc(100dvh-32px)] w-full',
  drawer: 'drawer static h-full w-full',
  sheet: 'sheet max-h-[90dvh] touch-none',
  page: 'flex h-full w-full flex-col overflow-y-auto bg-ground',
};

// The negative margin leaves room for the focus ring, which a scrolling box would cut off.
export const BODY: Record<SurfaceForm, string> = {
  menu: 'contents',
  popover: '-m-1.5 flex min-h-0 flex-col gap-4 overflow-y-auto p-1.5',
  list: 'contents',
  dialog: '-m-1.5 flex min-h-0 flex-col gap-[18px] overflow-y-auto p-1.5',
  drawer: 'bd min-h-0 overflow-y-auto',
  sheet: 'bd min-h-0 touch-pan-y overflow-y-auto',
  page: 'flex flex-col gap-6 px-4 pt-2 pb-6 min-[600px]:px-6',
};

export const BUTTONS: Record<SurfaceForm, string> = {
  menu: '',
  popover: 'row g8 sp flex-wrap',
  list: 'row g8 sp flex-wrap p-1.5',
  dialog: 'ft flex-wrap',
  drawer: 'ft flex-wrap',
  sheet: 'ft flex-wrap',
  page: 'flex flex-wrap gap-3 px-4 pb-6 min-[600px]:px-6',
};

export const STACKED_BUTTONS = 'flex flex-col gap-2 px-4 pb-5';

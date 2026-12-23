import { signal } from '@angular/core';

import { MenuEntry, MenuStep, PickListState } from '../../shared/ui/surface';
import { ChoicesData } from './surfaces-patterns-content';

/* The boards' own synthetic data. */

const BLACK = '#2A2D2B';

const WHITE = '#F7F7F4';

const collections = signal([
  { id: 'workshop', text: 'Workshop', checked: true },
  { id: 'apartment', text: 'Apartment', checked: false },
  { id: 'parser', text: 'Parser tests', checked: false },
]);

/** Parser tests always fails, to show the row that goes back. */
const COLLECTION_STEP: MenuStep = {
  title: 'Add to a collection',
  ticks: collections,
  save: (id, checked) => {
    if (id === 'parser') {
      return Promise.reject(new Error('No answer'));
    }

    collections.update((all) =>
      all.map((collection) => (collection.id === id ? { ...collection, checked } : collection)),
    );

    return Promise.resolve();
  },
  failed: (tick) => `${tick.text} isn’t changed. Filamentry didn’t answer.`,
  actions: [{ text: 'New collection', icon: 'plus' }],
};

export function modelMenu(onArchive: () => void): readonly MenuEntry[] {
  return [
    { text: 'Edit details', icon: 'edit' },
    { text: 'Add to favourites', icon: 'star' },
    { text: 'Add to a collection', icon: 'folder', step: COLLECTION_STEP },
    { text: 'Add a file', icon: 'plus' },
    'separator',
    { text: 'Archive', hint: 'You can undo this', icon: 'reset', run: onArchive },
  ];
}

export const SORT_MENU: readonly MenuEntry[] = [
  { group: 'Sort by' },
  { text: 'Last opened first', chosen: true },
  { text: 'Last printed first', chosen: false },
  { text: 'Newest first', hint: 'By the day you added it', chosen: false },
  { text: 'Name, A to Z', chosen: false },
  { text: 'Least filament first', hint: 'Unknown amounts come last', chosen: false },
  { group: 'Show as' },
  { text: 'Grid', chosen: true },
  { text: 'List', chosen: false },
  'separator',
  { text: 'Select models', icon: 'check' },
];

export const PLANNED_MENU: readonly MenuEntry[] = [
  { text: 'Edit details', icon: 'edit' },
  {
    text: 'Archive',
    icon: 'reset',
    unavailable: 'It’s in your plan. Take it out of the plan first.',
  },
];

export function archivedMenu(onDelete: () => void): readonly MenuEntry[] {
  return [
    { text: 'Open', icon: 'lib' },
    { text: 'Put back in the library', icon: 'folder' },
    'separator',
    { text: 'Delete for good', hint: 'Can’t be undone', icon: 'x', danger: true, run: onDelete },
  ];
}

export const VERSIONS_MENU: readonly MenuEntry[] = [
  { text: 'Compare versions', icon: 'compare', unavailable: 'There is only one version' },
  { text: 'Download original', icon: 'upload' },
  { text: 'Suggest tags', icon: 'ai', unavailable: 'AI is off. Turn it on in Settings.' },
];

export const OFFLINE_MENU: readonly MenuEntry[] = [
  { group: 'Can’t reach Filamentry, so nothing can be saved' },
  { text: 'Edit details', icon: 'edit', unavailable: true },
  { text: 'Add to favourites', icon: 'star', unavailable: true },
  { text: 'Archive', icon: 'reset', unavailable: true },
  { text: 'Copy link', icon: 'link' },
];

export const MATERIAL_FILTER: ChoicesData = {
  choices: [
    { text: 'PETG' },
    { text: 'PLA' },
    { text: 'Unknown', hint: '2 models have no material' },
  ],
  chosen: 'PETG',
  show: 'Show 6 models',
};

export const COLOUR_FILTER: ChoicesData = {
  choices: [
    { text: 'Black', colour: BLACK },
    { text: 'White', colour: WHITE },
  ],
  chosen: 'Black',
  show: 'Show 9 models',
};

export const MATERIALS: PickListState<string> = {
  status: 'ready',
  options: ['PETG', 'PLA', 'ABS', 'Other', 'Unknown'].map((text) => ({ value: text, text })),
};

export const SPOOLS: PickListState<string> = {
  status: 'ready',
  options: [
    {
      value: 'black-b',
      text: 'Black B',
      detail: '158 g left, measured',
      group: 'Enough for plate 06, 150 g',
      picture: { kind: 'spool', colour: BLACK, netGrams: 158 },
    },
    {
      value: 'black-a',
      text: 'Black A',
      unavailable: '18 g free, 174 g reserved',
      group: 'Not enough',
      picture: { kind: 'spool', colour: BLACK, netGrams: 192 },
    },
    {
      value: 'black-c',
      text: 'Black C',
      unavailable: '14 g free, 162 g reserved',
      group: 'Not enough',
      picture: { kind: 'spool', colour: BLACK, netGrams: 176 },
    },
  ],
};

export const COLLECTIONS: PickListState<string> = {
  status: 'ready',
  options: [
    'Apartment',
    'Cables',
    'Crème set',
    'Kitchen',
    'Lab',
    'Office',
    'Parser tests',
    'Workshop',
  ].map((text) => ({ value: text, text })),
};

export const DELETE_FILES = {
  title: 'Delete 3 files?',
  names: ['sleeve-a.stl', 'sleeve-b.stl', 'sleeve-notes.pdf'],
  consequence: 'Prints and notes stay. This can’t be undone.',
  keep: 'Keep files',
  delete: 'Delete 3 files',
};

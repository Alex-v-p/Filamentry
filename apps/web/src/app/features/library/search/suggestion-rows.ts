/** The groups of the list under the search field: boards G20, G21, G24 and G27. */
import { formatGrams } from '../../../core/format/grams';
import type { components } from '../../../core/api/generated/api';
import type { SearchGroup, SearchList, SearchRow } from '../../../core/shell/search-suggestions';
import { thumbnailUrl } from '../data/device-copy';
import { reasonPhrase } from './search-words';

type Schemas = components['schemas'];

export type CatalogueSuggestions = Schemas['CatalogueSuggestions'];

type ModelSuggestion = Schemas['ModelSuggestion'];

type NameSuggestion = Schemas['NameSuggestion'];

type SpoolSuggestion = Schemas['SpoolSuggestion'];

/** The newest of the recent searches that show. */
const RECENT_SHOWN = 3;

/** What is offered when nothing was ever searched (board G24.7). */
const EXAMPLES = ['25 mm', 'muurdoorvoer', 'PETG'];

export interface SuggestionActions {
  openModel: (suggestion: ModelSuggestion) => void;

  openTag: (tagId: string) => void;

  openCollection: (collectionId: string) => void;

  openSavedSearch: (searchId: string) => void;

  clearRecent: () => void;
}

export interface EmptyFieldData {
  recent: readonly Schemas['RecentSearch'][];

  saved: readonly Schemas['SavedSearchCount'][];

  /** False until both lists answered: no examples before that is known. */
  isKnown: boolean;
}

const count = (number: number) => `${number} ${number === 1 ? 'model' : 'models'}`;

function group(
  label: string | null,
  rows: readonly SearchRow[],
  isSeparated = false,
): SearchGroup[] {
  return rows.length === 0 ? [] : [{ label, rows, isSeparated }];
}

const text = (value: string) => ({ text: value, ranges: [] });

/** The list of an empty field: recent and saved searches, or examples the first time. */
export function emptyFieldList(
  data: EmptyFieldData,
  actions: SuggestionActions,
  questions: readonly SearchRow[] = [],
): SearchList {
  const recent = data.recent.slice(0, RECENT_SHOWN).map((search) => ({
    id: `recent-${search.id}`,
    label: text(search.text),
    icon: 'history' as const,
    searchFor: search.text,
  }));
  const saved = data.saved.map((search) => ({
    id: `saved-${search.id}`,
    label: text(search.name),
    icon: 'filter' as const,
    trailing: String(search.models),
    leadsToList: true,
    run: () => actions.openSavedSearch(search.id),
  }));
  const clear = {
    id: 'clear-recent',
    label: text('Clear recent searches'),
    icon: 'x' as const,
    run: actions.clearRecent,
  };

  const ask = group('Example questions', questions, true);

  if (data.isKnown && recent.length === 0 && saved.length === 0) {
    const examples = EXAMPLES.map((words) => ({
      id: `example-${words}`,
      label: text(words),
      icon: 'search' as const,
      searchFor: words,
    }));

    return {
      hint: 'Try a name, a tag, a size or a note',
      groups: [...group(null, examples), ...ask],
      announcement: '',
    };
  }

  return {
    hint: null,
    groups: [
      ...group('Recent searches', recent),
      ...group('Saved searches', saved),
      ...group(null, recent.length > 0 ? [clear] : [], true),
      ...ask,
    ],
    announcement: '',
  };
}

function modelRow(model: ModelSuggestion, actions: SuggestionActions): SearchRow {
  const isName = model.reason.field === 'name';

  return {
    id: `model-${model.model_id}`,
    label: { text: model.name, ranges: isName ? model.reason.ranges : [] },
    isDemo: model.is_demo,
    detail: isName ? undefined : reasonPhrase(model.reason),
    pictureUrl: model.preview_file_id ? thumbnailUrl(model.preview_file_id) : null,
    run: () => actions.openModel(model),
  };
}

function nameRow(
  kind: 'tag' | 'collection',
  item: NameSuggestion,
  open: (id: string) => void,
): SearchRow {
  return {
    id: `${kind}-${item.id}`,
    label: { text: item.name, ranges: item.ranges },
    icon: kind === 'collection' ? 'folder' : undefined,
    trailing: count(item.models),
    leadsToList: true,
    run: () => open(item.id),
  };
}

/** What the spool row says, for a screen reader: the arrows don't reach a row without a choice. */
function spoolSentence(row: SearchRow): string {
  return `Spool ${[row.label.text, row.code].filter(Boolean).join(' ')}: ${row.detail}.`;
}

/**
 * A whole spool code. It says what the spool is.
 *
 * It is plain text until the spool's page exists (D4): without `run` it can't be clicked, the
 * arrow keys skip it and Enter shows all results. D4 gives it a `run` that opens that page.
 */
function spoolRow({ spool, ...found }: SpoolSuggestion): SearchRow {
  const colour = found.colour_name?.toLowerCase();
  const filament = colour ? `${found.material}, ${colour}` : found.material;
  let amount = 'Unknown';

  if (found.is_used_up) {
    amount = 'used up';
  } else if (found.net_g !== null) {
    amount = `${formatGrams(found.net_g, 0)} on the spool`;
  }

  return {
    id: `spool-${spool.spool_id}`,
    label: text(spool.label),
    isDemo: found.is_demo,
    code: spool.code ?? undefined,
    detail: `${filament}. ${amount}`,
    spool: {
      colour: found.colour_hex,
      netGrams: found.net_g === null ? null : Number(found.net_g),
    },
  };
}

function searchRow(words: string, label: string, detail?: string): SearchRow {
  return { id: 'all-results', label: text(label), detail, icon: 'search', searchFor: words };
}

/**
 * The list while words are typed. `answer` may still be that of the words before; null while
 * there is none, and `'failed'` when the newest one didn't load.
 */
export function typedList(
  words: string,
  answer: CatalogueSuggestions | 'failed' | null,
  isCurrent: boolean,
  actions: SuggestionActions,
  questions: readonly SearchRow[] = [],
): SearchList {
  const ask = group(null, questions, true);
  const all = searchRow(words, `Show all results for “${words}”`);

  if (answer === null) {
    return { hint: null, groups: [...group(null, [all]), ...ask], announcement: '' };
  }

  if (answer === 'failed') {
    const failure = {
      id: 'failed',
      label: text('Suggestions didn’t load'),
      detail: 'Press Enter to search anyway',
      icon: 'warn' as const,
    };

    return {
      hint: null,
      groups: [...group(null, [failure, searchRow(words, `Search for “${words}”`)]), ...ask],
      announcement: 'Suggestions didn’t load',
    };
  }

  const { library, spool } = answer;
  const spools = spool ? [spoolRow(spool)] : [];
  const groups = [
    ...group('Spools', spools),
    ...group(
      'Models',
      library.models.map((model) => modelRow(model, actions)),
    ),
    ...group(
      'Tags',
      library.tags.map((tag) => nameRow('tag', tag, actions.openTag)),
    ),
    ...group(
      'Collections',
      library.collections.map((item) => nameRow('collection', item, actions.openCollection)),
    ),
  ];
  const found = groups.reduce((sum, one) => sum + one.rows.length, 0);

  if (found === 0 && isCurrent) {
    const everywhere = searchRow(
      words,
      `Search everywhere for “${words}”`,
      'Also looks in notes, file names and sources',
    );

    return {
      hint: `No model, tag or collection starts with “${words}”`,
      groups: [...group(null, [everywhere]), ...ask],
      announcement: 'No suggestions',
    };
  }

  return {
    hint: null,
    groups: [...groups, ...group(null, [all], groups.length > 0), ...ask],
    announcement: [
      ...spools.map(spoolSentence),
      `${found} ${found === 1 ? 'suggestion' : 'suggestions'}`,
    ].join(' '),
  };
}

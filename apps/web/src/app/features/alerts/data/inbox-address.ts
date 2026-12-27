/** What the inbox keeps in its address (docs/design/D7.md, the table of routes). */
import {
  FilterCodec,
  choiceFilter,
  oneFlag,
  pageFilter,
  textFilter,
} from '../../../core/data/url-filters';
import type { AlertKind } from './alert-types';

export const WHEN = ['today', '7d', '30d', 'all'] as const;

export type When = (typeof WHEN)[number];

/** The word of each kind in the address, in the order of board C20. */
export const KIND_ADDRESS: Record<AlertKind, string> = {
  possible_problem: 'possible',
  printer_failure: 'failed',
  needs_attention: 'needs-you',
  temperature: 'temperature',
  camera: 'camera',
  status: 'status',
  hours: 'hours',
  filament: 'filament',
  ended: 'ended',
  folders: 'folders',
};

export const ALERT_KINDS = Object.keys(KIND_ADDRESS) as AlertKind[];

/** From this many characters on, the words are searched for. */
export const SEARCH_FROM = 2;

/** `kind=failed,camera`; an unknown word is ignored. */
export function kindsFilter(): FilterCodec<AlertKind[]> {
  return {
    fallback: [],
    read: (values) => {
      const words = values.flatMap((value) => value.split(','));

      return ALERT_KINDS.filter((kind) => words.includes(KIND_ADDRESS[kind]));
    },
    write: (kinds) =>
      kinds.length
        ? [
            ALERT_KINDS.filter((kind) => kinds.includes(kind))
              .map((kind) => KIND_ADDRESS[kind])
              .join(','),
          ]
        : [],
  };
}

/** A local day, `2026-01-14`. */
function dayFilter(): FilterCodec<string> {
  const read = (text: string) =>
    /^\d{4}-\d{2}-\d{2}$/.test(text) && !Number.isNaN(Date.parse(text)) ? text : '';

  return {
    fallback: '',
    read: (values) => read(values[0] ?? ''),
    write: (value) => (value ? [value] : []),
  };
}

export const inboxSpec = {
  look: oneFlag(),
  kind: kindsFilter(),
  when: choiceFilter(WHEN, 'today'),
  from: dayFilter(),
  to: dayFilter(),
  q: textFilter(),
  page: pageFilter(),
};

export interface InboxView {
  look: boolean;
  kind: AlertKind[];
  when: When;
  from: string;
  to: string;
  q: string;
  page: number;
}

export function searchWords(view: Pick<InboxView, 'q'>): string {
  const words = view.q.trim();

  return words.length >= SEARCH_FROM ? words : '';
}

/**
 * The period that is asked for. A search that starts on Today looks over all dates; a period the
 * owner chose stays.
 */
export function periodOf(view: InboxView): When {
  return view.when === 'today' && searchWords(view) ? 'all' : view.when;
}

/** The normal view has groups. "To look at" alone keeps it. */
export function isNormalView(view: InboxView): boolean {
  return (
    view.kind.length === 0 &&
    view.when === 'today' &&
    !view.from &&
    !view.to &&
    !searchWords(view)
  );
}

export function inboxQuery(view: InboxView, limit: number, offset: number) {
  return {
    kind: view.kind.length ? view.kind : undefined,
    when: periodOf(view),
    from: view.from || undefined,
    to: view.to || undefined,
    to_look_at: view.look || undefined,
    q: searchWords(view) || undefined,
    limit,
    offset,
  };
}

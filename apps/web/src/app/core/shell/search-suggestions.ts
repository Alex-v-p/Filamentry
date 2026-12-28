/**
 * What the search field lists under itself while it is open. The shell draws the list and moves
 * through it; the library says what is in it (`SEARCH_SUGGESTIONS`, provided in app.config.ts).
 */
import { InjectionToken, Signal, signal } from '@angular/core';
import type { UrlTree } from '@angular/router';

import type { IconName } from '../../shared/ui/icon/icons';

/** `text.slice(start, end)` matched what was typed. */
export interface SearchMark {
  start: number;

  end: number;
}

export interface SearchText {
  text: string;

  ranges: readonly SearchMark[];
}

export interface SearchRow {
  id: string;

  label: SearchText;

  detail?: SearchText | string;

  /** A sample item, which carries the "Demo" mark where marks show. */
  isDemo?: boolean;

  isSample?: boolean;

  /** Choosing the row leads to a list that isn't a search for the typed words. */
  leadsToList?: boolean;

  /** Muted, after the label: a spool code. */
  code?: string;

  /** At the right: a number. */
  trailing?: string;

  icon?: IconName;

  /** A small picture instead of the icon; null when there is none to show. */
  pictureUrl?: string | null;

  /** A spool drawn instead of the icon. */
  spool?: { colour: string | null; netGrams: number | null };

  /** Choosing the row searches for these words. */
  searchFor?: string;

  /** Choosing the row does this. A row without it or `searchFor` only says something. */
  run?: () => void;
}

export interface SearchGroup {
  /** Null: no heading. */
  label: string | null;

  rows: readonly SearchRow[];

  /** A line above it. */
  isSeparated?: boolean;
}

export interface SearchList {
  /** A sentence above the groups. */
  hint: string | null;

  groups: readonly SearchGroup[];

  /** Read out when it changes: `"3 suggestions"`. Empty: nothing to say. */
  announcement: string;
}

export interface SearchSuggestionSource {
  readonly list: Signal<SearchList>;

  /** The list opens with these words in the field. */
  opened(words: string): void;

  typed(words: string): void;

  /** A search was started with Enter or a row. */
  searched(words: string): void;

  /** Where a search from this address leads; null for the library without filters. */
  resultsUrl(currentUrl: string, words: string): UrlTree | null;

  /** Where clearing the search leads from a list; null from a page that is no list. */
  clearedUrl(currentUrl: string): UrlTree | null;
}

export const EMPTY_SEARCH_LIST: SearchList = { hint: null, groups: [], announcement: '' };

export const SEARCH_SUGGESTIONS = new InjectionToken<SearchSuggestionSource>('SEARCH_SUGGESTIONS', {
  providedIn: 'root',
  factory: () => ({
    list: signal(EMPTY_SEARCH_LIST),
    opened: () => undefined,
    typed: () => undefined,
    searched: () => undefined,
    resultsUrl: () => null,
    clearedUrl: () => null,
  }),
});

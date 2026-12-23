import { isNewerVersion } from './merge';

/** The state that one control has for the item. */
export interface Reading<State> {
  control: object;
  state: State;

  /** The version of the item it was read with; null when the control doesn't know it. */
  version: number | null;
}

/** What is saved, as far as this browser knows. */
export interface KnownState<State> {
  state: State;

  /** At least this version. After an own save the newest one is higher, but nobody said which. */
  version: number | null;

  /** This browser saved it, so what a new control brings can be from before that. */
  isOwnSave: boolean;
}

/**
 * The controls of one item can each have their own copy of it, and an old copy may not win. With
 * versions the newest one counts. Without them a copy that changes says something new, and so does
 * the copy of a new control, unless this browser saved the item itself since.
 */
export function withReadings<State>(
  known: KnownState<State> | null,
  readings: readonly Reading<State>[],
  before: readonly Reading<State>[],
  same: (first: State, second: State) => boolean,
): KnownState<State> {
  let newest = known;

  for (const reading of readings) {
    const earlier = before.find(({ control }) => control === reading.control);

    if (newest === null || isNews(newest, reading, earlier, same)) {
      newest = {
        state: reading.state,
        version: reading.version ?? newest?.version ?? null,
        isOwnSave: newest?.isOwnSave ?? false,
      };
    }
  }

  return newest!;
}

function isNews<State>(
  known: KnownState<State>,
  { state, version }: Reading<State>,
  earlier: Reading<State> | undefined,
  same: (first: State, second: State) => boolean,
): boolean {
  if (version !== null && known.version !== null) {
    return isNewerVersion(version, known.version);
  }

  return earlier ? !same(earlier.state, state) : !known.isOwnSave;
}

/** The highest of two versions. */
export function newestVersion(first: number | null, second: number | null): number | null {
  return isNewerVersion(second, first) ? second : first;
}

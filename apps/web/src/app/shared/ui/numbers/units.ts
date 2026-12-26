/** The other amounts of board P12. `null` means unknown; the caller writes "Unknown". */
import { fromThousandths, toThousandths } from '../../../core/format/decimal';
import { shownMinutes } from '../../../core/format/duration';
import { CountWords, groupThousands } from './amounts';

/** `"45 s"`, `"45 min"`, `"1 h 15 min"`, `"76 h 38 min"`. Rounded as `shownMinutes` says. */
export function formatPrintTime(seconds: number | null | undefined): string | null {
  if (seconds === null || seconds === undefined || !Number.isFinite(seconds) || seconds < 0) {
    return null;
  }

  if (seconds < 60) {
    return `${Math.floor(seconds)} s`;
  }

  const totalMinutes = shownMinutes(seconds);
  const hours = Math.floor(totalMinutes / 60);
  const minutes = totalMinutes % 60;

  if (hours === 0) {
    return `${minutes} min`;
  }

  return minutes === 0 ? `${hours} h` : `${hours} h ${minutes} min`;
}

/** `"24 %"`. Rounded down, so that nothing reads 100 % before it is done. */
export function formatPercent(percent: number | null | undefined): string | null {
  return percent === null || percent === undefined || !Number.isFinite(percent)
    ? null
    : `${Math.floor(percent)} %`;
}

/** `"205 °C"` */
export function formatTemperature(celsius: number | null | undefined): string | null {
  return celsius === null || celsius === undefined || !Number.isFinite(celsius)
    ? null
    : `${Math.round(celsius)} °C`;
}

/** `"€ 0.34"` from an exact decimal string. */
export function formatMoney(euros: string | null | undefined): string | null {
  const thousandths = toThousandths(euros);

  return thousandths === null ? null : `€ ${groupThousands(fromThousandths(thousandths, 2))}`;
}

/** `"1 plate"`, `"12 plates"`, and `"None"` for a counted 0. */
export function formatCount(count: number | null | undefined, words: CountWords): string | null {
  if (count === null || count === undefined) {
    return null;
  }

  if (count === 0) {
    return 'None';
  }

  return `${groupThousands(String(count))} ${count === 1 ? words.one : words.many}`;
}

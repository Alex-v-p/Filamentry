/**
 * The words that say how samples count in a total (D0, "Demo mark"). The numbers come from each
 * screen. Use them only while the marks show; without marks totals simply count the samples.
 */
import { groupThousands } from './amounts';
import type { CountWords } from './amounts';

function counted(count: number, words: CountWords): string {
  return `${groupThousands(String(count))} ${count === 1 ? words.one : words.many}`;
}

/** A sum of own items only: `"640 g, without 7 sample spools"`. */
export function totalWithoutSamples(total: string, samples: number, words: CountWords): string {
  if (samples === 0) {
    return total;
  }

  const sampleWords = { one: `sample ${words.one}`, many: `sample ${words.many}` };

  return `${total}, without ${counted(samples, sampleWords)}`;
}

/** In place of a total when nothing own of that kind exists, never 0: `"No spools of your own yet"`. */
export function noneOfYourOwn(words: CountWords): string {
  return `No ${words.many} of your own yet`;
}

/** Above a list, matching its rows: `"8 spools, 7 of them Demo"`. */
export function countWithDemo(total: number, demo: number, words: CountWords): string {
  const count = counted(total, words);

  return demo === 0 ? count : `${count}, ${demoShare(demo)}`;
}

/** `"2 of them Demo"` */
export function demoShare(demo: number): string {
  return `${groupThousands(String(demo))} of them Demo`;
}

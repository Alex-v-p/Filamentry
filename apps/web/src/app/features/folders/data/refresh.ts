import { Signal, effect } from '@angular/core';

const BUSY_MS = 2_000;

const OTHERWISE_MS = 30_000;

/** Asks again often while something runs on the server, else now and then. */
export function keepFresh(isBusy: Signal<boolean>, reload: () => void): void {
  effect((onCleanup) => {
    const timer = setInterval(reload, isBusy() ? BUSY_MS : OTHERWISE_MS);

    onCleanup(() => clearInterval(timer));
  });
}

import { DOCUMENT } from '@angular/common';
import { DestroyRef, Injectable, Signal, inject, signal } from '@angular/core';

import { PhoneForm } from '../../shared/ui/surface';

/** The three widths of docs/design/D0.md, "Shell", and whether the device is touched. */
@Injectable({ providedIn: 'root' })
export class Viewport {
  private readonly window = inject(DOCUMENT).defaultView;

  private readonly destroyRef = inject(DestroyRef);

  /** Below 900 px: the phone form. */
  readonly isPhone = inject(PhoneForm).isPhone;

  /** 900 to 1099 px: the narrowest desktop form. */
  readonly isCompact = this.matches('(min-width: 900px) and (max-width: 1099.98px)');

  readonly isTouch = this.matches('(pointer: coarse)');

  private matches(query: string): Signal<boolean> {
    const list = this.window?.matchMedia?.(query);
    const matches = signal(list?.matches ?? false);

    if (list) {
      const follow = () => matches.set(list.matches);

      list.addEventListener('change', follow);
      this.destroyRef.onDestroy(() => list.removeEventListener('change', follow));
    }

    return matches.asReadonly();
  }
}

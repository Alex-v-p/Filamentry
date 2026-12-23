import { BreakpointObserver } from '@angular/cdk/layout';
import { Signal, inject } from '@angular/core';
import { toSignal } from '@angular/core/rxjs-interop';
import { map } from 'rxjs';

const PHONE = '(max-width: 899.98px)';

/** True below 900 px, where the phone form applies. Call in an injection context. */
export function phoneViewport(): Signal<boolean> {
  const observer = inject(BreakpointObserver);
  const matches = observer.observe(PHONE).pipe(map((state) => state.matches));

  return toSignal(matches, { initialValue: observer.isMatched(PHONE) });
}

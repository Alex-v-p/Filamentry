import { BreakpointObserver } from '@angular/cdk/layout';
import { Injectable, inject } from '@angular/core';
import { toSignal } from '@angular/core/rxjs-interop';
import { map } from 'rxjs';

/** The same width as the phone form in components.css. */
export const PHONE_QUERY = '(width < 900px)';

/** Whether the window has the phone form: sheets and full pages instead of menus and drawers. */
@Injectable({ providedIn: 'root' })
export class PhoneForm {
  readonly isPhone = toSignal(
    inject(BreakpointObserver)
      .observe(PHONE_QUERY)
      .pipe(map((state) => state.matches)),
    { requireSync: true },
  );
}

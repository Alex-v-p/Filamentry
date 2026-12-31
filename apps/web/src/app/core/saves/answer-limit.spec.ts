import { HttpEvent, HttpEventType, HttpResponse } from '@angular/common/http';
import { Subject } from 'rxjs';

import { withUploadLimit } from './answer-limit';

describe('withUploadLimit', () => {
  beforeEach(() => vi.useFakeTimers());

  afterEach(() => vi.useRealTimers());

  function upload() {
    const events = new Subject<HttpEvent<string>>();
    const seen: unknown[] = [];

    withUploadLimit(events).subscribe({
      next: (body) => seen.push(body),
      error: (error: Error) => seen.push(error.name),
    });

    return { events, seen };
  }

  it('gives a slow upload all the time it needs while it gets on', () => {
    const { events, seen } = upload();

    for (let loaded = 1; loaded <= 6; loaded++) {
      vi.advanceTimersByTime(14_000);
      events.next({ type: HttpEventType.UploadProgress, loaded });
    }

    events.next(new HttpResponse({ body: 'stored' }));
    expect(seen).toEqual(['stored']);
  });

  it('gives up 15 s after the last byte', () => {
    const { events, seen } = upload();

    events.next({ type: HttpEventType.UploadProgress, loaded: 1, total: 1 });
    vi.advanceTimersByTime(15_000);

    expect(seen).toEqual(['TimeoutError']);
  });
});

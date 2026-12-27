import { HttpErrorResponse } from '@angular/common/http';
import { Observable, of, throwError } from 'rxjs';

import { ApiProblem } from '../../../core/api/problem';
import { DraftStore } from './draft-store';
import type { ImportDetail } from './import-types';
import type { ImportsApi } from './imports-api';

const detail = (version: number, draft: Record<string, unknown> = {}) =>
  ({ id: 'one', version, draft }) as unknown as ImportDetail;

const stale = new ApiProblem({
  kind: 'problem',
  status: 409,
  code: 'changed_elsewhere',
  detail: 'It was changed on another device.',
  correlationId: null,
});

const lost = ApiProblem.from(new HttpErrorResponse({ status: 0 }));

interface Sent {
  body: { version: number; changes: Record<string, unknown> };
  key: string;
}

/** A server that answers each change with the next of `answers`. */
function server(loads: ImportDetail[], answers: Observable<ImportDetail>[]) {
  const sent: Sent[] = [];
  const api = {
    detail: () => of(loads.shift()!),
    changeDraft: (_id: string, body: Sent['body'], key: string) => {
      sent.push({ body, key });

      return answers.shift()!;
    },
  } as unknown as ImportsApi;

  return { api, sent };
}

describe('DraftStore', () => {
  it('saves again by itself when only the version moved on', async () => {
    const { api, sent } = server(
      [detail(1), detail(2)],
      [throwError(() => stale), of(detail(3, { description: 'Mine' }))],
    );
    const store = new DraftStore(api, 'one');

    store.change({ description: 'Mine' }, true);
    await vi.waitFor(() => expect(store.hasUnsaved()).toBe(false));

    expect(sent.map((one) => one.body.version)).toEqual([1, 2]);
    expect(sent[1].body.changes).toEqual({ description: 'Mine' });
    expect(sent[1].key).not.toBe(sent[0].key);
    expect(store.conflicts()).toEqual([]);
  });

  it('asks about a field that both sides changed, and keeps the other fields', async () => {
    const { api, sent } = server(
      [detail(1), detail(2, { name: 'Theirs' })],
      [throwError(() => stale), of(detail(3)), of(detail(4))],
    );
    const store = new DraftStore(api, 'one');

    store.change({ name: 'Mine', licence: 'CC0' }, true);
    await vi.waitFor(() => expect(sent).toHaveLength(2));

    expect(store.conflicts()).toEqual(['name']);
    expect(sent[1].body.changes).toEqual({ licence: 'CC0' });
    expect(store.draft().name).toBe('Mine');

    store.settle('mine');
    await vi.waitFor(() => expect(store.hasUnsaved()).toBe(false));

    expect(sent[2].body.changes).toEqual({ name: 'Mine' });
  });

  it('keeps an open question when another newer version comes first', async () => {
    const theirs = { description: 'Theirs' };
    const { api, sent } = server(
      [detail(1), detail(2, theirs), detail(3, { ...theirs, name: 'Their name' })],
      [throwError(() => stale), throwError(() => stale), of(detail(4, theirs))],
    );
    const store = new DraftStore(api, 'one');

    store.change({ description: 'Mine' }, true);
    await vi.waitFor(() => expect(store.conflicts()).toEqual(['description']));
    store.change({ licence: 'CC0' }, true);
    await vi.waitFor(() => expect(sent).toHaveLength(3));

    expect(store.conflicts()).toEqual(['description']);
    expect(sent[2].body.changes).toEqual({ licence: 'CC0' });
    expect(store.draft().description).toBe('Mine');
  });

  it('sends an unanswered change again as it was, before newer ones', async () => {
    const { api, sent } = server(
      [detail(1)],
      [
        throwError(() => lost),
        of(detail(2, { description: 'A' })),
        of(detail(3, { description: 'AB' })),
      ],
    );
    const store = new DraftStore(api, 'one');

    store.change({ description: 'A' }, true);
    await vi.waitFor(() => expect(store.notSaved()).not.toBeNull());
    store.change({ description: 'AB' }, true);
    await vi.waitFor(() => expect(store.hasUnsaved()).toBe(false));

    expect(sent[1]).toEqual(sent[0]);
    expect(sent[2].body).toMatchObject({ version: 2, changes: { description: 'AB' } });
  });
});

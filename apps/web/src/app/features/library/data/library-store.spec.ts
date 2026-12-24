import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';

import { Toasts } from '../../../shared/ui/toast';
import { ModelActions } from '../tiles/model-actions';
import { DEVICE_STORAGE } from './device-storage';
import { LibraryStore } from './library-store';
import { memoryStorage, model, question } from './library-testing';
import type { ModelSummary } from './library-types';

const LIST = '/api/v1/catalogue/models';

const many = (count: number, from = 0) =>
  Array.from({ length: count }, (_, index) => model({ id: `m${from + index}` }));

describe('LibraryStore', () => {
  async function setup(items: ModelSummary[]) {
    TestBed.configureTestingModule({
      providers: [
        provideHttpClient(),
        provideHttpClientTesting(),
        { provide: DEVICE_STORAGE, useValue: memoryStorage().storage },
      ],
    });

    const store = TestBed.inject(LibraryStore);
    const http = TestBed.inject(HttpTestingController);

    const sent = (matches: (url: string) => boolean) =>
      vi.waitFor(() => {
        const [found] = http.match((request) => matches(request.url));

        expect(found).toBeDefined();

        return found;
      });

    const answer = async (rows: ModelSummary[], total = rows.length) => {
      const request = await sent((url) => url === LIST);

      request.flush({ items: rows, total, limit: 24, offset: 0, search: null });
      TestBed.tick();

      return request.request;
    };

    const listed = () => store.models().map((one) => one.id);

    store.open();
    store.show(question(), 24);
    TestBed.tick();
    await answer(items);

    return { store, sent, answer, listed };
  }

  it('keeps new models out of a refresh, so that they wait behind "Show them"', async () => {
    const { store, answer, listed } = await setup(many(2));

    store.list.reload();
    await answer([model({ id: 'new' }), ...many(2)]);

    expect(listed()).toEqual(['m0', 'm1']);
    expect(store.total()).toBe(2);
  });

  it('takes a model off after a change of the owner, and leaves the others in place', async () => {
    const { store, answer, listed } = await setup(many(3));

    store.refresh();
    await answer([model({ id: 'm2' }), model({ id: 'm0' })]);

    expect(listed()).toEqual(['m0', 'm2']);
  });

  it('shows more than 200 new models in two requests', async () => {
    const { store, answer, listed } = await setup(many(1));

    store.showNewest(212).subscribe();

    const first = await answer(many(200, 100), 213);

    expect(first.params.get('limit')).toBe('200');

    const second = await answer(many(12, 300), 213);

    // The one listed model and the 212 new ones: a list that is shown in full asks for all of them.
    expect([second.params.get('offset'), second.params.get('limit')]).toEqual(['200', '13']);
    expect(listed().length).toBe(213);
  });

  it('puts a model added since on top of a partly shown list', async () => {
    const { store, answer, listed } = await setup([]);
    const added = model({ id: 'new', added_at: '2999-01-01T00:00:00Z' });

    store.list.reload();
    await answer(many(24), 30);
    store.showNewest(1).subscribe();
    await answer([added], 31);

    expect(listed().slice(0, 2)).toEqual(['new', 'm0']);
    expect(store.total()).toBe(31);
  });

  it('starts a partly shown list again when the waiting model is an older one', async () => {
    const { store, answer, listed } = await setup([]);
    const done = vi.fn();

    store.list.reload();
    await answer(many(24), 30);
    store.showNewest(1).subscribe(done);

    // The newest one is an old row of this list that isn't on screen.
    await answer([model({ id: 'm29' })], 31);
    await answer([model({ id: 'joined' }), ...many(23)], 31);

    expect(listed().slice(0, 2)).toEqual(['joined', 'm0']);
    expect(listed()).not.toContain('m29');
    expect(store.total()).toBe(31);
    expect(done).toHaveBeenCalledWith(null);
  });

  it('archives at once and puts the model back in its place on Undo', async () => {
    const { store, sent, listed } = await setup(many(3));
    const done = vi.spyOn(TestBed.inject(Toasts), 'success').mockImplementation(() => undefined);
    const archived = async () => {
      const request = await sent((url) => url === '/api/v1/catalogue/archive');

      request.flush({ done: [], failed: [] });
    };

    TestBed.inject(ModelActions).archive(store.models()[1], document.body);
    await archived();
    await vi.waitFor(() => expect(listed()).toEqual(['m0', 'm2']));

    done.mock.calls[0][1]!.action!.run();
    await archived();

    await vi.waitFor(() => expect(listed()).toEqual(['m0', 'm1', 'm2']));
  });

  it('turns the star back when the server refuses it', async () => {
    const { store, sent } = await setup(many(1));
    const refused = vi.spyOn(TestBed.inject(Toasts), 'error').mockImplementation(() => undefined);

    TestBed.inject(ModelActions).setFavourite(store.models()[0], true, 'all', document.body);

    expect(store.models()[0].favourite).toBe(true);

    const request = await sent((url) => url.endsWith('/favourite'));

    request.flush(
      { title: 'No', detail: 'Not allowed.', status: 409, code: 'conflict' },
      { status: 409, statusText: 'Conflict' },
    );

    await vi.waitFor(() => expect(refused).toHaveBeenCalled());
    expect(store.models()[0].favourite).toBe(false);
  });

  const favourites = (store: LibraryStore) => store.models().map((one) => one.favourite);

  it('keeps a filter change going when a star is set before its answer', async () => {
    const { store, answer, listed } = await setup(many(2));

    store.show(question({ material: ['PETG'] }), 24);
    TestBed.tick();
    store.patch('m1', { favourite: true });

    expect(store.list.outdated()).toBe(true);

    await answer(many(1, 1));

    expect(listed()).toEqual(['m1']);
    expect(favourites(store)).toEqual([true]);
  });

  it('keeps "Show 24 more" going when a star is set before its answer', async () => {
    const { store, answer, listed } = await setup(many(24));

    store.show(question(), 48);
    TestBed.tick();
    store.patch('m0', { favourite: true });
    await answer(many(30), 30);

    expect(listed().length).toBe(30);
    expect(favourites(store)[0]).toBe(true);
  });

  it('still knows that the list failed after a star, so that it is tried again', async () => {
    const { store, sent } = await setup(many(2));

    store.show(question({ material: ['PETG'] }), 24);
    TestBed.tick();
    (await sent((url) => url === LIST)).flush(null, { status: 500, statusText: 'Failed' });
    store.patch('m0', { favourite: true });

    expect(store.list.problem()).not.toBeNull();
    expect(store.list.outdated()).toBe(true);
    expect(favourites(store)).toEqual([true, false]);
  });
});

import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';

import { Connection } from '../../../core/shell/connection';
import { DEVICE_STORAGE } from '../data/device-storage';
import { facts, memoryStorage, model } from '../data/library-testing';
import { ModelPreview } from './model-preview';

describe('a tile without a picture', () => {
  beforeEach(() => {
    TestBed.configureTestingModule({
      providers: [
        provideHttpClient(),
        provideHttpClientTesting(),
        { provide: DEVICE_STORAGE, useValue: memoryStorage().storage },
      ],
    });
  });

  async function render() {
    const fixture = TestBed.createComponent(ModelPreview);

    fixture.componentRef.setInput('model', model({ preview_state: 'making' }));
    await fixture.whenStable();

    const http = TestBed.inject(HttpTestingController);
    const text = () => (fixture.nativeElement as HTMLElement).textContent?.trim();

    const answer = async (beingAdded: boolean) => {
      const state = facts({ beingAdded });
      const [request] = http.match((sent) => sent.url === '/api/v1/catalogue/facts');

      request.flush(state.state === 'ready' ? [state.facts] : []);
      await fixture.whenStable();
    };

    return { fixture, text, answer };
  }

  it('says that the preview is being made only while a file is being read', async () => {
    const { text, answer } = await render();

    await answer(true);

    expect(text()).toBe('Making the preview');
  });

  it('says the preview is pending when the file is read and the job is queued', async () => {
    const { text, answer } = await render();

    await answer(false);

    expect(text()).toBe('Preview pending');
  });

  it('still shows a failure when the server reports one', async () => {
    const fixture = TestBed.createComponent(ModelPreview);

    fixture.componentRef.setInput('model', model({ preview_state: 'failed' }));
    await fixture.whenStable();

    expect((fixture.nativeElement as HTMLElement).textContent?.trim()).toBe(
      'The preview couldn’t be made',
    );
  });

  it('claims neither without a connection', async () => {
    const connection = TestBed.inject(Connection);

    connection.missed();
    connection.missed();

    const { text } = await render();

    expect(text()).toBe('');
  });
});

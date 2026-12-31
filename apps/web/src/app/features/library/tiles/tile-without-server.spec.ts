import { TestBed } from '@angular/core/testing';
import { provideHttpClient } from '@angular/common/http';
import { provideHttpClientTesting } from '@angular/common/http/testing';

import { Connection } from '../../../core/shell/connection';
import { cleanUpPage, setUpSurfaces, settle } from '../../../shared/ui/surface/surface-testing';
import { DEVICE_STORAGE } from '../data/device-storage';
import { LibraryAddress } from '../data/library-address';
import { memoryStorage, model } from '../data/library-testing';
import { ModelRow } from '../list/model-row';
import { LibrarySelection } from '../select/library-selection';
import { ModelTile } from './model-tile';
import { TileMenu } from './tile-menu';

async function setup({ phone = false } = {}) {
  await setUpSurfaces({
    phone,
    providers: [
      provideHttpClient() as never,
      provideHttpClientTesting(),
      { provide: DEVICE_STORAGE, useValue: memoryStorage(null).storage },
      LibraryAddress,
      LibrarySelection,
    ],
  });

  return {
    goOffline: () => {
      const connection = TestBed.inject(Connection);

      connection.missed();
      connection.missed();
    },
  };
}

afterEach(cleanUpPage);

describe('a model without the server', () => {
  it('has a star that does nothing when pressed, not even a message', async () => {
    const { goOffline } = await setup();
    const tile = TestBed.createComponent(ModelTile);

    tile.componentRef.setInput('model', model());
    goOffline();
    await settle();
    tile.nativeElement.querySelector('[aria-pressed]').click();
    await settle();

    expect(document.querySelector('app-toast')).toBeNull();
  });

  it('can’t be ticked in a row, so that selecting can’t start', async () => {
    const { goOffline } = await setup();
    const row = TestBed.createComponent(ModelRow);

    row.componentRef.setInput('model', model());
    await settle();
    expect(row.nativeElement.querySelector('input[type=checkbox]')).not.toBeNull();

    goOffline();
    await settle();

    expect(row.nativeElement.querySelector('input[type=checkbox]')).toBeNull();
  });
});

describe('the menu of a tile on a phone', () => {
  it('is titled with the name of the model', async () => {
    await setup({ phone: true });

    const origin = document.querySelector<HTMLElement>('#opener')!;

    TestBed.inject(TileMenu).open(model(), origin, { place: 'all', selection: null });
    await settle();

    const title = document.querySelector('.cdk-overlay-pane h2');

    expect(title?.textContent?.trim()).toBe('Cable comb');
  });
});

import { keepFocusNear } from './focus-return';

/** Three tiles as the grid draws them: the card and its heading are inside the marked element. */
function tiles(): HTMLElement[] {
  document.body.innerHTML = `
    <main>
      <h1>Favourites</h1>
      ${['one', 'two', 'three']
        .map(
          (name) => `
            <div data-row>
              <article>
                <h3><a href="#${name}">${name}</a></h3>
                <button>star</button>
              </article>
            </div>`,
        )
        .join('')}
    </main>`;

  return [...document.querySelectorAll<HTMLElement>('[data-row]')];
}

/** The observer reports a removal a moment later. */
const settle = () => new Promise((resolve) => setTimeout(resolve));

afterEach(() => (document.body.innerHTML = ''));

describe('the focus when a tile goes', () => {
  function press(tile: HTMLElement): void {
    const button = tile.querySelector('button')!;

    button.focus();
    keepFocusNear(button);
  }

  it('moves to the next tile', async () => {
    const [first, second] = tiles();

    press(first);
    first.remove();
    await settle();

    expect(document.activeElement).toBe(second.querySelector('a'));
  });

  it('moves to the heading of the page, not of a tile, when the whole grid goes', async () => {
    const all = tiles();

    press(all[2]);
    all.forEach((tile) => tile.remove());
    await settle();

    expect(document.activeElement).toBe(document.querySelector('h1'));
  });
});

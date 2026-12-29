/** After adding, the row of the new spool gets the focus. The list is another part's to draw. */
const WAIT_MS = 100;

const MOST_TRIES = 30;

export function focusNewRow(document: Document, link: string): void {
  let tries = 0;

  const look = () => {
    const row = document.querySelector<HTMLElement>(`a[data-spool][href="${link}"]`);

    if (row) {
      row.focus();
    } else if (++tries < MOST_TRIES) {
      setTimeout(look, WAIT_MS);
    }
  };

  // After the drawer has closed and given the focus back.
  setTimeout(look, WAIT_MS);
}

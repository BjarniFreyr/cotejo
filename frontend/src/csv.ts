import { download } from './ui';

/** A year of 0, which is not known, should come as null: an empty cell. */
export type Cell = string | number | null | undefined;
export type Row = Cell[];

/** Between names in one cell: `;` is in many titles, and is what divides the columns. */
export const listed = (names: string[]) => names.join(' | ');

const written = (value: Cell) => {
  // Excel in Portuguese, and `read.csv2` in R, take the comma for the decimals.
  const text = typeof value === 'number' ? String(value).replace('.', ',') : value ?? '';
  return /[;"\r\n]/.test(text) ? `"${text.replaceAll('"', '""')}"` : text;
};

/** The first row has the names of the columns. The mark at the beginning is how Excel knows that it is UTF-8. */
export const toCsv = (rows: Row[]) => `\ufeff${rows.map((r) => `${r.map(written).join(';')}\r\n`).join('')}`;

export const saveCsv = (name: string, rows: Row[]) => download(`${name}.csv`, toCsv(rows), 'text/csv');

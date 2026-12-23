import type { ReactNode } from "react";

interface Column {
  label: string;
  /** A share of the width, such as "41%". */
  width?: string;
}

/**
 * Records to look up. The rows are the caller's `<tr>`: `th scope="row"`
 * first, `td.act` for the control of a row, `tr.grp` for the name of a group
 * and `tr.sel` for a picked row. On a phone each row becomes a block and the
 * control stands at its top right.
 */
export function Table({
  label,
  columns,
  children,
}: {
  label: string;
  /** The last one, over the controls, has no words on the screen. */
  columns: Column[];
  children: ReactNode;
}) {
  return (
    <table className="ch-table" aria-label={label}>
      <thead>
        <tr>
          {columns.map((column, index) => (
            <th key={index} scope="col" style={{ width: column.width }}>
              {column.label || <br />}
            </th>
          ))}
        </tr>
      </thead>
      <tbody>{children}</tbody>
    </table>
  );
}

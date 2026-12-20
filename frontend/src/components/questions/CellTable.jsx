export default function CellTable({ cells }) {
  const rows = new Map();
  for (const cell of cells) {
    if (!rows.has(cell.row)) rows.set(cell.row, []);
    if (!rows.get(cell.row).some((c) => c.col === cell.col))
      rows.get(cell.row).push(cell);
  }
  return (
    <div className="table-scroll">
      <table>
        <caption>Supporting table cells</caption>
        <tbody>
          {[...rows]
            .sort((a, b) => a[0] - b[0])
            .map(([row, cols]) => (
              <tr key={row}>
                {cols
                  .sort((a, b) => a.col - b.col)
                  .map((cell) => {
                    const Tag =
                      cell.column_header || cell.row_header ? 'th' : 'td';
                    return (
                      <Tag
                        key={cell.col}
                        rowSpan={cell.row_span || 1}
                        colSpan={cell.col_span || 1}
                      >
                        {cell.text || '—'}
                      </Tag>
                    );
                  })}
              </tr>
            ))}
        </tbody>
      </table>
    </div>
  );
}

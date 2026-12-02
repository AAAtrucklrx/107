import { useWorkspaceDialog } from "../workspaces/WorkspaceActivity";
import { ChevronRight } from "lucide-react";
import { Children, createContext, isValidElement, useContext, useRef, type ReactElement, type ReactNode } from "react";
import { Sheet } from "../ui/Sheet";
import "../styles/answer-tables.css";

type TableElement = ReactElement<{ children?: ReactNode; alt?: string }>;
type TableRow = { cells: TableElement[]; header: boolean };

/** A detail sheet defers citation navigation until Radix releases its focus trap. */
export const TableCitationContext = createContext((openSource: () => void) => openSource());

function textOf(node: ReactNode): string {
  return Children.toArray(node).map((child) => {
    if (typeof child === "string" || typeof child === "number") return String(child);
    if (!isValidElement<{ children?: ReactNode; alt?: string }>(child)) return "";
    return child.type === "img" ? child.props.alt ?? "" : textOf(child.props.children);
  }).join("");
}

function rowsOf(children: ReactNode, header = false): TableRow[] {
  return Children.toArray(children).flatMap((child): TableRow[] => {
    if (!isValidElement<{ children?: ReactNode }>(child)) return [];
    if (child.type === "tr") {
      const cells = Children.toArray(child.props.children).filter(
        (cell): cell is TableElement => isValidElement(cell) && (cell.type === "td" || cell.type === "th"),
      );
      return cells.length ? [{ cells, header: header || cells.every((cell) => cell.type === "th") }] : [];
    }
    if (child.type === "thead" || child.type === "tbody" || child.type === "tfoot") {
      return rowsOf(child.props.children, child.type === "thead");
    }
    return [];
  });
}

/** Compact presentation only: the sanitized Markdown children remain intact in details. */
export function MarkdownResultTable({ children }: { children?: ReactNode }) {
  const [open, setOpen] = useWorkspaceDialog();
  const followCitation = useContext(TableCitationContext);
  const pendingCitation = useRef<(() => void) | null>(null);
  const rows = rowsOf(children);
  const body = rows.filter((row) => !row.header);
  const headings = rows.find((row) => row.header)?.cells ?? [];
  const columnCount = Math.max(0, ...rows.map((row) => row.cells.length));
  const compact = body.length > 2 || columnCount >= 4 || rows.some((row) => row.cells.some((cell) => textOf(cell.props.children).length > 48));

  if (!compact) {
    return <div className="answer-table-inline" role="region" aria-label="回答表格，可横向滚动" tabIndex={0}>
      <table>{children}</table>
    </div>;
  }

  const primaryColumn = headings.findIndex((cell) => /^(课程名称|课程名|课程|教室|活动名称|活动|名称|项目)$/.test(textOf(cell.props.children).trim()));
  const firstColumn = primaryColumn >= 0 ? primaryColumn : /^([#＃]|序号|序)$/.test(textOf(headings[0]?.props.children).trim()) && columnCount > 1 ? 1 : 0;
  const secondaryColumn = Array.from({ length: columnCount }, (_, index) => index).find(
    (index) => index !== firstColumn && !/^([#＃]|序号|序)$/.test(textOf(headings[index]?.props.children).trim()),
  );

  return <div className="answer-table-preview">
    <div className="answer-table-preview__meta">表格 · {body.length} 行 · {columnCount} 列</div>
    <ul className="answer-table-preview__rows" aria-label="表格摘要">
      {body.slice(0, 2).map((row, index) => <li key={index}>
        <div className="answer-table-preview__name">
          {textOf(row.cells[firstColumn]?.props.children).trim() ? row.cells[firstColumn]?.props.children : `第 ${index + 1} 项`}
        </div>
        {secondaryColumn !== undefined && row.cells[secondaryColumn] && <div className="answer-table-preview__value">
          {headings[secondaryColumn] && <span>{textOf(headings[secondaryColumn].props.children)} · </span>}
          {row.cells[secondaryColumn].props.children}
        </div>}
      </li>)}
    </ul>
    <Sheet title="表格详情" description={`共 ${body.length} 行 · ${columnCount} 列，完整信息如下。`} open={open} onOpenChange={setOpen}
      onCloseAutoFocus={(event) => {
        const openSource = pendingCitation.current;
        if (!openSource) return;
        event.preventDefault();
        pendingCitation.current = null;
        followCitation(openSource);
      }}
      trigger={<button type="button" className="answer-table-preview__open">查看表格（{body.length} 行）<ChevronRight size={15} aria-hidden="true" /></button>}>
      <div className="markdown-body answer-table-detail">
        <div className="answer-table-detail__scroll" role="region" aria-label="完整回答表格，可横向滚动" tabIndex={0} data-wide={columnCount >= 4}>
          <TableCitationContext.Provider value={(openSource) => { pendingCitation.current = openSource; setOpen(false); }}>
            <table>{children}</table>
          </TableCitationContext.Provider>
        </div>
      </div>
    </Sheet>
  </div>;
}

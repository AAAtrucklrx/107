import type { Claim, Source } from "../types";

const statusLabels: Record<string, string> = {
  attributed: "单一来源参考", confirmed: "已核实", conflict: "存在分歧",
  insufficient: "证据不足", generated: "未逐项核验",
};

/** Only atomic, quote-bound claims warrant a per-claim verification label. */
export function ClaimCheckList({ claims, sources = [], onSource }: {
  claims: Claim[]; sources?: Source[]; onSource?: (sourceId: string) => void;
}) {
  const factual = claims.filter((claim) => claim.kind !== "chitchat");
  if (!factual.length) return null;
  const atomic = factual.filter((claim) => claim.verification_scope === "claim"
    || (!claim.verification_scope && claim.evidence?.some((item) => item.evidence_type === "web")));
  const hasAnswerMetadata = atomic.length !== factual.length;
  return <>
    {hasAnswerMetadata && <p className="claim-check__summary">{sources.length ? "以下资料是本次回答的参考依据，未对整篇回答逐项核验。" : "本次回答未提供可逐项核验的原文依据。"}</p>}
    {atomic.length > 0 && <ol className="claim-check-list">
      {atomic.map((claim) => <li key={claim.claim_id} className="claim-check">
        <span className={`claim-check__badge claim-check__badge--${claim.status}`}>{statusLabels[claim.status] ?? "未逐项核验"}</span>
        <div className="claim-check__body">
          <span className="claim-check__text">{claim.text}</span>
          {(claim.evidence ?? []).map((item, index) => {
            const source = sources.find((candidate) => candidate.source_id === item.source_id);
            return <div className="claim-check__evidence" key={`${item.source_id}-${index}`}>
              <span>{item.relation === "contradicts" ? "相反依据" : item.relation === "context" ? "背景资料" : "对应依据"} </span>
              {source && onSource && <button type="button" className="citation-link" onClick={() => onSource(source.source_id)} aria-label={`查看来源 ${source.citation}`}>[{source.citation}]</button>}
              {item.quote ? <blockquote>{item.quote}{item.quote_truncated && "…（摘录已截取）"}</blockquote> : <small>此回答未保留对应原句。</small>}
            </div>;
          })}
        </div>
      </li>)}
    </ol>}
  </>;
}

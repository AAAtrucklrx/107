import * as Collapsible from "@radix-ui/react-collapsible";
import { ChevronDown, FileCheck2 } from "lucide-react";
import type { Claim, Source } from "../types";
import { SourceList } from "./SourceList";
import { ClaimCheckList } from "./ClaimCheckList";

const stageLabels: Record<string, string> = {
  local_retrieval: "本地资料检索", web_search: "联网搜索", web_fetch: "尝试读取公开页面",
  evidence_check: "证据检查", completed: "回答已完成", cancelled: "查询已停止",
};

export function AnswerEvidence({ sources, claims, limitations, stages, cached, open, onOpenChange, sourceElementId, onSource }: {
  sources: Source[]; claims: Claim[]; limitations: string[]; stages: string[]; cached: boolean;
  open: boolean; onOpenChange: (open: boolean) => void;
  sourceElementId: (id: string) => string; onSource: (id: string) => void;
}) {
  const actions = [...new Set(stages.map((stage) => stageLabels[stage]).filter(Boolean))];
  if (cached) actions.unshift("本次使用已保存的回答");
  if (!sources.length && !claims.length && !limitations.length && !actions.length) return null;
  return <Collapsible.Root className="answer-evidence" open={open} onOpenChange={onOpenChange}>
    <Collapsible.Trigger className="answer-evidence__trigger">
      <FileCheck2 size={14} aria-hidden="true" /><span>查询过程与来源{sources.length ? ` · ${sources.length} 条来源` : ""}</span>
      <ChevronDown size={14} data-open={open} aria-hidden="true" />
    </Collapsible.Trigger>
    <Collapsible.Content className="answer-evidence__content">
      {!!actions.length && <ul className="answer-evidence__stages">{actions.map((action) => <li key={action}>{action}</li>)}</ul>}
      {!!sources.length && <><h3 className="answer-evidence__section-title">本次参考资料</h3><SourceList sources={sources} sourceElementId={sourceElementId} /></>}
      {(!!claims.length || !!limitations.length) && <h3 className="answer-evidence__section-title">依据与限制</h3>}
      <ClaimCheckList claims={claims} sources={sources} onSource={onSource} />
      {!!limitations.length && <ul className="answer-evidence__limitations">{limitations.map((item, index) => <li key={index}>{item}</li>)}</ul>}
    </Collapsible.Content>
  </Collapsible.Root>;
}

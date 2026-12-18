"""Allowlisted operational facts. Never serialize runner context or model reasoning."""
from math import isfinite
from agents.qa.intents import INTENTS
from xiaowo_web.chat.models import AnswerBundle

TOOLS = frozenset("search_web search_faq get_faq_categories search_campus_notices query_faculty_and_org query_schedule query_daily_schedule find_empty_room query_grade calc_gpa query_exam search_all_lessons search_courses get_semester_list query_course_selection query_program collect_preferences recommend_courses compare_courses analyze_teacher get_course_reviews get_my_program get_program_progress plan_semester compare_programs add_event get_day_view get_week_view check_conflict import_schedule check_course_conflict evaluate_selection_pressure render_link query_activities get_my_young_overview get_my_young_pending".split())
OUTCOMES = frozenset("needs_input ok empty partial auth_required unavailable unsupported error legacy".split())
TERMINALS = frozenset("cancelled failed UPSTREAM_TIMEOUT INTERNAL_ERROR completed local_answer cache_hit web_answer EVIDENCE_INSUFFICIENT GENERATION_TIMEOUT_PARTIAL WEB_DISABLED WEB_UNAVAILABLE CRAWL_BLOCKED web_evidence_conflict web_evidence_reference web_evidence_confirmed AI_GENERATED".split())
COMPLETIONS = frozenset("unified_answer conversation_complete clarification_needed local_answer_sufficient web_result web_error_local_fallback web_insufficient_local_fallback local_mode private_boundary web_cache tool_terminal login_required world_answer public_subtask_result preserve_local_partial".split())
PHASES = frozenset("classify_retrieve local_qa public_evidence search fetch compose".split())


def _number(value):
    return round(value, 2) if type(value) in (int, float) and isfinite(value) and 0 <= value <= 86_400_000 else None


def run_diagnostics(bundle: AnswerBundle, total_ms: float) -> dict:
    signal = bundle.retrieval or {}
    tools = []
    for item in (signal.get("tool_outcomes") or [])[:24]:
        if not isinstance(item, dict) or item.get("tool") not in TOOLS:
            continue
        tools.append({"tool": item["tool"],
                      "outcome": item.get("outcome") if item.get("outcome") in OUTCOMES else "unknown",
                      "scope": item.get("scope") if item.get("scope") in {"account", "public"} else "unknown"})
    timings = signal.get("phase_timings_ms") or {}
    tool_timings = [{"tool": t["tool"], "elapsed_ms": _number(t.get("elapsed_ms"))}
                    for t in (signal.get("tool_timings_ms") or [])[:24]
                    if isinstance(t, dict) and t.get("tool") in TOOLS]
    usage = {key: signal[key] if type(signal.get(key)) is int and signal[key] >= 0 else None
             for key in ("model_calls", "input_tokens", "output_tokens")}
    if bundle.cache_kind:
        usage = dict.fromkeys(usage, 0)
    return {"schema_version": 1, **usage,
            "first_content_ms": _number(signal.get("first_content_ms")),
            "intent": bundle.intent if bundle.intent in INTENTS else "unknown",
            "terminal_reason": bundle.terminal_reason if bundle.terminal_reason in TERMINALS else "unknown",
            "completion_reason": signal.get("completion_reason") if signal.get("completion_reason") in COMPLETIONS else None,
            "web_attempted": signal.get("web_attempted") if type(signal.get("web_attempted")) is bool else None,
            "cache_kind": bundle.cache_kind if bundle.cache_kind in {"local", "web"} else None,
            "candidate_count": _number(signal.get("candidate_count")),
            "candidates_found": signal.get("candidates_found") if type(signal.get("candidates_found")) is bool else None,
            "generation_degraded": signal.get("generation_degraded") if type(signal.get("generation_degraded")) is bool else None,
            "rewrite_used": bool(bundle.rewritten_query), "rewrite_ms": _number(bundle.rewrite_ms),
            "rewrite_fallback": bundle.rewrite_fallback if type(bundle.rewrite_fallback) is bool else None,
            "tools": tools, "tool_timings_ms": tool_timings,
            "phase_timings_ms": {key: _number(value) for key, value in timings.items()
                                 if key in PHASES and _number(value) is not None},
            "tool_rounds": signal.get("tool_rounds") if type(signal.get("tool_rounds")) is int and 0 <= signal["tool_rounds"] <= 5 else None,
            "total_ms": _number(total_ms), "answer_chars": len(bundle.markdown),
            "card_count": len(bundle.structured),
            "row_count": sum(len(t.get("rows") or []) for t in bundle.structured if isinstance(t, dict)),
            "source_count": len(bundle.sources), "truncated": bool(bundle.truncated)}

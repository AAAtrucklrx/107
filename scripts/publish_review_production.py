"""首次审核发布。默认只读预览，--commit 将入选资料及索引写入指定目标。"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import replace
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from xiaowo_web.review.promotion import publish_production
from xiaowo_web.settings import WebSettings


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-db", type=Path, required=True, help="提供 demo 已审核条目的 review.db")
    parser.add_argument("--target-db", type=Path, help="目标 production 库，默认与源库相同")
    parser.add_argument("--campus-db", type=Path, help="用于排除官方条目的 campus_kb.db，默认使用当前发布库")
    parser.add_argument("--evidence-dir", type=Path, help="目标服务的 XIAOWO_WEB_EVIDENCE_DIR")
    parser.add_argument("--chroma-dir", type=Path, help="目标服务的 XIAOWO_PUBLISHED_CHROMA_DIR")
    parser.add_argument("--bm25-dir", type=Path, help="目标服务的 XIAOWO_PUBLISHED_BM25_DIR")
    parser.add_argument("--item-id", action="append", default=[], help="只发布此 demo item_id，可重复")
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--dry-run", action="store_true", help="预览清洗结果（默认），不创建库或索引")
    modes.add_argument("--commit", action="store_true", help="确认写入目标库并发布索引")
    args = parser.parse_args(argv)
    settings = WebSettings.from_env()
    target = (args.target_db or args.source_db).resolve()
    # A test/backup DB gets colocated artifacts unless paths are explicitly supplied.
    configured_target = target == settings.review_db_path
    evidence = (args.evidence_dir or (settings.web_evidence_dir if configured_target
                                      else target.with_name(target.name + ".evidence"))).resolve()
    chroma = args.chroma_dir or (settings.published_chroma_dir if configured_target
                                 else evidence / "approved" / "chroma")
    bm25 = args.bm25_dir or (settings.published_bm25_dir if configured_target
                             else evidence / "approved" / "bm25")
    settings = replace(settings, review_db_path=target, web_evidence_dir=evidence,
                       published_chroma_dir=chroma.resolve(), published_bm25_dir=bm25.resolve())
    release = ROOT / "data" / "campus_kb_current"
    campus_db = args.campus_db or ((release if release.is_symlink() else ROOT / "data") / "campus_kb.db")
    result = publish_production(args.source_db, campus_db, settings, commit=args.commit,
                                item_ids=tuple(args.item_id))
    print(json.dumps({"target_db": str(target), "evidence_dir": str(evidence),
                      "chroma_dir": str(chroma), "bm25_dir": str(bm25), **result},
                     ensure_ascii=False, indent=2))
    if args.commit and result["generation_id"] is None:
        print("没有可激活的 production 代数。请查看筛选结果。", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

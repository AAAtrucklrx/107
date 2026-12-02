"""Initialize or sync the local campus knowledge base."""
import argparse
import asyncio
import re
import sys
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from campus_kb.collectors import LINKED_LAB_HOSTS, SCHOOL_DIRECTORIES, collect_notices, collect_school_faculty
from campus_kb.reconciler import MARKDOWN_DIR, REPORT_PATH, Reconciler, counts, date_in, write_report
from campus_kb.store import DB_PATH, Notice, open_db, save_notice, utc_now, write_transaction


def sync_repair_guide(connection):
    path = MARKDOWN_DIR / "生活/校园报修指南.md"
    title, *sections = re.split(r"^## +([^\n]+)\n", path.read_text(encoding="utf-8-sig"), flags=re.M)
    fields = dict(zip(sections[::2], sections[1::2]))
    notice = Notice(
        "ustc-notices", "https://www.ustc.edu.cn/info/1366/26083.htm", 1,
        title.removeprefix("# ").strip(), department="中国科学技术大学", category="校园报修",
        content_text=f"{fields['正文'].strip()}\n\n关键词：{fields['关键词'].strip()}",
        published_at=date_in(fields["最后更新"]),
    ).cleaned()
    # The editable guide is the source of truth for this one curated row.
    entity_key = "curated:campus-repair-guide"
    with write_transaction(connection):
        row = connection.execute(
            "SELECT * FROM campus_notices WHERE source_id=? AND category=? AND is_active=1",
            (notice.source_id, notice.category),
        ).fetchone()
        if row is None:
            save_notice(connection, notice, entity_key, None)
            return "校园报修指南已入库（Tier 1）"
        if (row["entity_key"], row["content_hash"], row["published_at"]) != (
            entity_key, notice.content_hash, notice.published_at,
        ):
            connection.execute(
                """UPDATE campus_notices SET entity_key=?, title=?, content_text=?, published_at=?,
                       fetched_at=?, content_hash=?
                   WHERE id=?""",
                (entity_key, notice.title, notice.content_text, notice.published_at,
                 utc_now(), notice.content_hash, row["id"]),
            )
            return "校园报修指南已更新（Tier 1）"
        return "校园报修指南已是最新（Tier 1）"


def print_source(run):
    tally = " ".join(f"{action}={count}" for action, count in counts(run.decisions).items())
    needs_ocr = sum(action == "needs_ocr" for action, _, _ in run.decisions)
    details = " · " + "；".join(run.notes) if run.notes else ""
    print(f"{run.name} · {run.status} · 抓取 {run.fetched} · {tally} "
          f"needs_ocr={needs_ocr} 失败={run.failed}{details}", flush=True)


def main():
    parser = argparse.ArgumentParser(description="同步本地校园权威知识库")
    parser.add_argument("--init-only", action="store_true", help="只初始化 DB 和种子（默认）")
    parser.add_argument("--diff-only", action="store_true", help="离线比对库内有效通知与本地 Markdown")
    parser.add_argument("--collect-notices", action="store_true", help="采集公网通知")
    parser.add_argument("--notice-source", choices=("library",), help="限定通知采集信源，供单源复测")
    parser.add_argument("--limit-per-source", type=int, default=20, help="通知单源上限，默认 20")
    parser.add_argument("--collect-pdfs", action="store_true", help="采集官方政策 PDF")
    parser.add_argument("--pdf-limit", type=int, default=6, help="单个 PDF 信源上限，默认 6")
    parser.add_argument("--collect-faculty", action="store_true", help="采集官网师资及院系")
    parser.add_argument("--collect-school-faculty", action="store_true", help="采集各学院师资及其链接的白名单实验室")
    parser.add_argument("--collect-linked-labs", action="store_true", help="复查已收录学者主页上的实验室子站链接")
    parser.add_argument("--lab-host", action="append", default=[], metavar="HOST",
                        help="额外允许的公开科大实验室精确域名，可重复")
    parser.add_argument("--collect-labs", action="store_true", help="采集官方实验室和科研团队主页")
    parser.add_argument("--faculty-limit", type=int, default=60, help="校级师资、每个学院及现行主页复查各自的条目上限，默认 60")
    parser.add_argument("--refresh-existing", action="store_true", help="允许重新抓取已入库的有效师资主页")
    parser.add_argument("--faculty-resume-since", type=datetime.fromisoformat, metavar="TIMESTAMP",
                        help="恢复刷新时跳过从指定 ISO 时间（含时区）至今已核验的师资主页")
    parser.add_argument("--import-wechat-urls", type=Path, metavar="FILE", help="逐行导入微信文章链接")
    parser.add_argument("--import-wechat-dir", type=Path, metavar="DIR", help="离线导入微信文章 Markdown 目录")
    parser.add_argument("--allow-community", action="store_true", help="允许将非白名单公众号文章作为 Tier 3 导入")
    parser.add_argument("--build-vectors", action="store_true", help="同步独立校园向量库")
    parser.add_argument("--all", action="store_true", help="采集通知、政策、师资、实验室并同步向量库")
    args = parser.parse_args()
    for option in ("limit-per-source", "pdf-limit", "faculty-limit"):
        if getattr(args, option.replace("-", "_")) < 1:
            parser.error(f"--{option} 必须是正整数")
    importing_wechat = bool(args.import_wechat_urls or args.import_wechat_dir)
    if (args.init_only or args.diff_only) and sum((
        args.init_only, args.diff_only, args.collect_notices, args.collect_pdfs,
        args.collect_faculty, args.collect_school_faculty, args.collect_linked_labs, args.collect_labs,
        args.build_vectors, args.all, importing_wechat,
    )) > 1:
        parser.error("--init-only 和 --diff-only 必须单独使用")
    if args.notice_source and not (args.collect_notices or args.all):
        parser.error("--notice-source 需要 --collect-notices 或 --all")
    if args.lab_host:
        from campus_kb.guards import CollectionError, check_url

        if not (args.collect_school_faculty or args.collect_linked_labs or args.all):
            parser.error("--lab-host 需要学院师资或关联实验室采集选项")
        for host in args.lab_host:
            if not re.fullmatch(r"(?:[a-z0-9][a-z0-9-]*\.)+ustc\.edu\.cn", host):
                parser.error("--lab-host 需要 ustc.edu.cn 下的精确小写主机名")
            try:
                check_url(f"https://{host}/", {host})
            except CollectionError as exc:
                parser.error(str(exc))
    if args.refresh_existing and not (args.collect_faculty or args.all):
        parser.error("--refresh-existing 需要 --collect-faculty 或 --all")
    if args.faculty_resume_since and (not args.refresh_existing or args.faculty_resume_since.tzinfo is None):
        parser.error("--faculty-resume-since 需要 --refresh-existing 和含时区的 ISO 时间")
    if args.allow_community and not importing_wechat:
        parser.error("--allow-community 需要微信导入选项")
    if args.import_wechat_urls and not args.import_wechat_urls.is_file():
        parser.error("--import-wechat-urls 需要现有文件")
    if args.import_wechat_dir and not args.import_wechat_dir.is_dir():
        parser.error("--import-wechat-dir 需要现有目录")

    phase2 = any((args.collect_pdfs, args.collect_faculty, args.collect_school_faculty, args.collect_linked_labs,
                  args.collect_labs, args.build_vectors, args.all))
    with closing(open_db(DB_PATH)) as connection:
        if not (phase2 or args.collect_notices or args.diff_only or importing_wechat):
            print(f"数据库 {DB_PATH}")
            return 0
        reconciler = Reconciler(connection)
        runs, summary = [], []
        if args.collect_notices or args.all:
            runs.extend(collect_notices(connection, reconciler, args.limit_per_source,
                                        on_source=print_source, source_id=args.notice_source))
        if args.collect_pdfs or args.all:
            from campus_kb.pdf_ingest import collect_pdfs

            runs.extend(collect_pdfs(connection, reconciler, args.pdf_limit, on_source=print_source))
        if args.collect_faculty or args.all:
            from campus_kb.entities import collect_faculty

            start = datetime.now(timezone.utc).isoformat(timespec="seconds")
            print(f"师资采集开始 {start}", flush=True)
            runs.extend(collect_faculty(connection, args.faculty_limit, on_source=print_source,
                                        refresh_existing=args.refresh_existing,
                                        resume_since=(args.faculty_resume_since.astimezone(timezone.utc)
                                                      .isoformat(timespec="seconds")
                                                      if args.faculty_resume_since else None),
                                        on_progress=lambda message: print(message, flush=True)))
        if args.collect_school_faculty or args.collect_linked_labs or args.all:
            runs.extend(collect_school_faculty(
                connection, args.faculty_limit,
                directories=SCHOOL_DIRECTORIES if args.collect_school_faculty or args.all else (),
                lab_hosts=LINKED_LAB_HOSTS.union(args.lab_host),
                scan_existing=args.collect_linked_labs or args.all, on_source=print_source,
            ))
        if args.collect_labs or args.all:
            from campus_kb.entities import collect_labs

            runs.extend(collect_labs(connection, on_source=print_source))
        if importing_wechat:
            from campus_kb.wechat_import import import_directory, import_urls

            if args.import_wechat_urls:
                run = asyncio.run(import_urls(args.import_wechat_urls, reconciler,
                                              allow_community=args.allow_community))
                runs.append(run)
                print_source(run)
            if args.import_wechat_dir:
                run = import_directory(args.import_wechat_dir, reconciler, allow_community=args.allow_community)
                runs.append(run)
                print_source(run)
        exit_code = 0
        if args.build_vectors or args.all:
            from campus_kb.vector_index import PERSIST_DIR, build_vectors

            summary.append(sync_repair_guide(connection))
            try:
                vectors = build_vectors(connection)
                size = sum(path.stat().st_size for path in PERSIST_DIR.rglob("*") if path.is_file())
                line = (f"向量库 {vectors.count} 切片，写入 {vectors.written}，清理 {vectors.removed}，"
                        f"embedder {vectors.mode} / {vectors.model}，{vectors.dimension} 维，{size:,} 字节")
                if vectors.dimension != 4096:
                    summary.append("本机实测向量维度与目标 qwen3-embedding 4096 维不同")
            except Exception as exc:
                # Avoid printing provider response data, which may contain credentials or source text.
                line = f"向量库构建失败（{type(exc).__name__}）"
                exit_code = 1
            summary.append(line)
        if phase2:
            units = connection.execute("SELECT count(*) FROM org_units WHERE is_active=1").fetchone()[0]
            connection.execute("PRAGMA wal_checkpoint(PASSIVE)").fetchone()
            database_size = DB_PATH.stat().st_size
            policies = connection.execute("SELECT count(*) FROM policy_docs WHERE is_active=1").fetchone()[0]
            labs = connection.execute("SELECT count(*) FROM research_labs WHERE is_active=1").fetchone()[0]
            scholars, course = connection.execute(
                "SELECT count(*), count(course_db_teacher_name) FROM scholars WHERE is_active=1"
            ).fetchone()
            summary.insert(0, f"有效单位 {units} · 有效政策 {policies} · 有效师资 {scholars} · "
                              f"课程教师关联 {course} · 有效实验室/团队 {labs}")
            summary.append(f"校园知识库 SQLite 数据文件 {database_size:,} 字节")
        decisions = (reconciler.stored_diff() if args.diff_only
                     else [decision for run in runs for decision in run.decisions])
        mode = "离线比对" if args.diff_only else "微信导入" if importing_wechat else "公网采集" if runs else "离线向量同步"
        write_report(REPORT_PATH, decisions, runs, reconciler.markdown_count, mode,
                     summary=summary, phase=2 if phase2 else 1)
        for line in summary:
            print(line)
        print(" ".join(f"{action}={count}" for action, count in counts(decisions).items()))
        print(f"报告 {REPORT_PATH}")
        print(f"数据库 {DB_PATH}")
        return exit_code


if __name__ == "__main__":
    sys.exit(main())

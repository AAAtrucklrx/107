"""Build the offline CI catalog in a fresh checkout. Never replace a developer's data."""
import argparse
import csv
import json
import os
import shutil
import sqlite3
from pathlib import Path
from tempfile import TemporaryDirectory

FIXTURE = Path(__file__).resolve().parent
SCHEMA = FIXTURE.parents[2] / "database/schema_course.sql"
TEACHERS = {2096: "马建辉, 龚伟", 4772: "马建辉", 4771: "李金龙"}


def load_courses(conn):
    with (FIXTURE / "catalog.tsv").open(encoding="utf-8") as source:
        for row in csv.DictReader(source, delimiter="\t"):
            course_id = int(row["id"])
            page = json.loads(row["page_ids"])[0]
            conn.execute(
                "INSERT INTO courses(id,name,dept,code,course_type,course_level,icourse_ids,rating_avg,rate_count) "
                "VALUES (:id,:name,:department,:code,:course_type,:course_level,:page_ids,:rating_avg,:rate_count)", row)
            conn.execute("INSERT INTO course_rates(course_id,rating_avg,rating_count) "
                         "VALUES (:id,:aggregate_avg,:aggregate_count)", row)
            teacher = TEACHERS.get(course_id, "")
            if teacher:
                conn.execute("INSERT OR IGNORE INTO teachers(name) VALUES (?)", (teacher,))
                conn.execute("INSERT INTO course_teachers(course_id,teacher_id,rating_avg,rating_count) "
                             "SELECT ?,id,?,? FROM teachers WHERE name=?",
                             (course_id, row["aggregate_avg"], row["aggregate_count"], teacher))
            # Text and review authors are deliberately synthetic. Distinct sentences
            # exercise excerpt deduplication and explicit attendance-evidence matching.
            for i in range(6 if teacher else 1):
                conn.execute("INSERT INTO reviews(course_id,icourse_id,review_iid,teacher,stars,content) "
                             "VALUES (?,?,?,?,?,?)",
                             (course_id, page, i + 1, teacher, 4,
                              f"合成回归样例 {i + 1}，测试考勤字段的文字为不点名。"))


def load_programs(conn):
    with (FIXTURE / "programs.tsv").open(encoding="utf-8") as source:
        for row in csv.DictReader(source, delimiter="\t"):
            conn.execute("INSERT OR IGNORE INTO programs VALUES (:id,:name,:college,:grade)", row)
            conn.execute("INSERT INTO program_courses(program_id,code,name,required,credit,category) "
                         "VALUES (:id,:course_code,:course_name,:required,:credit,:category)", row)
    plan = json.loads((FIXTURE / "3011.json").read_text(encoding="utf-8"))
    conn.execute("INSERT INTO programs VALUES (:pid,:name,:department,:grade)", plan)
    conn.executemany("INSERT INTO program_courses(program_id,code,name,required,credit,category,term,exam) "
                     "VALUES (3011,:code,:name,:required,:credit,:category,:term,:exam)", plan["courses"])


def build(root):
    database = root / "data/course_data.db"
    school_plan = root / "scripts/data/programs_jw/3011.json"
    if database.exists() or school_plan.exists():
        raise FileExistsError("Use a clean test checkout. Existing course data is preserved.")
    root.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=root) as temp:
        snapshot = Path(temp) / "catalog.db"
        with sqlite3.connect(snapshot) as conn:
            conn.executescript(SCHEMA.read_text(encoding="utf-8"))
            load_courses(conn)
            load_programs(conn)
        conn.close()
        plan = Path(temp) / "3011.json"
        shutil.copyfile(FIXTURE / "3011.json", plan)
        installed = []
        try:
            for source, destination in ((snapshot, database), (plan, school_plan)):
                destination.parent.mkdir(parents=True, exist_ok=True)
                os.link(source, destination)
                installed.append(destination)
        except OSError:
            for destination in installed:
                destination.unlink()
            raise


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    build(parser.parse_args().root)

"""Counts the Technology page states about the repo match the repo."""

import re
from pathlib import Path

from scripts.jobs import JOBS

ROOT = Path(__file__).resolve().parents[3]


def test_technology_page_job_count_matches_the_job_list():
    page = (ROOT / "apps/web/src/TechPlan.tsx").read_text()
    assert int(re.search(r"one shared list of (\d+) jobs", page).group(1)) == len(JOBS)

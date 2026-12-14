"""CI entry point for reviewed read-only API plans, explicitly invoked by qa.py pytest."""

import os
from pathlib import Path
import pytest

import api
from demo import local_page
from plan import load, validate
from qa import check_lock

root = Path(os.environ["QA_TEST_PROJECT"])
plan = load(root / "plan.json")
validate(plan)
check_lock(root, plan)
cases = [c for c in plan["cases"] if c.get("driver") == "api"]
if not cases:
    raise ValueError("没有 API 用例")


@pytest.fixture(scope="module")
def base():
    if plan.get("demo"):
        with local_page(root / "assets" / "demo.html") as url:
            yield url
    else:
        yield os.getenv("QA_API_URL") or plan.get("apiBase")


@pytest.mark.parametrize("case", cases, ids=[c["id"] for c in cases])
def test_contract(case, base):
    item = api.execute(case, base, demo=plan.get("demo", False))
    if item["status"] != "passed":
        pytest.fail(item["status"] + " · " + item["reason"], pytrace=False)

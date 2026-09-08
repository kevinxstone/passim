"""The CourtListener puller: firm parsing, the rate budget, and a whole run.

No network. The client caches by URL, so seeding the cache with fixtures
exercises main() end to end -- pagination, dedupe, filtering and the CSV --
without spending any of the day's 125 requests.
"""
import hashlib
import json
import sys
import time
import urllib.parse
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "outreach"))

import pull_attorneys as P  # noqa: E402


# ---- firm extraction --------------------------------------------------------

@pytest.mark.parametrize("contact, name, expect", [
    # the real blocks out of input/dor-pcun-opp.txt
    ("Innovation Law Lab\n333 SW 5th Ave., Suite 200\nPortland, OR 97204-1748",
     "Stephen W Manning", "Innovation Law Lab"),
    ("Justice Action Center\nPO Box 27280\nLos Angeles, CA 90027",
     "Esther H Sung", "Justice Action Center"),
    ("Covington & Burling LLP\nOne CityCenter, 850 Tenth Street, NW\n"
     "Washington, DC 20001-4956", "Stanley Young", "Covington & Burling LLP"),
    # the attorney's own name printed above the firm
    ("Curtis D. Kinsley\nKinsley & Chaudoin, PC\n9900 SW Greenburg Rd.\n"
     "Portland, OR 97223", "Curtis D. Kinsley", "Kinsley & Chaudoin, PC"),
    # a street-first block with no firm at all
    ("6580 Avenida Mirola\nLa Jolla, CA 92037", "Jane Roe", ""),
    ("", "Jane Roe", ""),
])
def test_firm_is_pulled_out_of_the_pacer_address_block(contact, name, expect):
    assert P.firm_from_contact(contact, name) == expect


def test_phone_and_email_lines_are_never_mistaken_for_a_firm():
    block = ("Tel: (503) 555-1212\njane@example.com\nRoe Law Group LLP\n"
             "1 Main St\nPortland, OR 97204")
    assert P.firm_from_contact(block, "Jane Roe") == "Roe Law Group LLP"


# ---- the request budget -----------------------------------------------------

def test_budget_persists_across_runs_and_refuses_past_the_daily_cap(tmp_path):
    path = tmp_path / "budget.json"
    now = time.time()
    path.write_text(json.dumps([now - 10] * P.PER_DAY))

    b = P.Budget(path)                       # a *fresh* object, as a re-run would
    assert b.remaining_today() == 0
    with pytest.raises(P.Budget.Exhausted) as e:
        b.wait_for_slot()
    assert "cached" in str(e.value)          # tells the operator it is resumable


def test_budget_forgets_requests_older_than_a_day(tmp_path):
    path = tmp_path / "budget.json"
    path.write_text(json.dumps([time.time() - 86_401] * P.PER_DAY))
    assert P.Budget(path).remaining_today() == P.PER_DAY


def test_the_first_request_of_a_run_is_not_delayed(tmp_path):
    b = P.Budget(tmp_path / "b.json")
    t = time.time()
    b.wait_for_slot()
    assert time.time() - t < 1
    assert b.remaining_today() == P.PER_DAY - 1


# ---- a whole run, off a seeded cache ---------------------------------------

def _seed(cache: Path, path: str, params: dict, body: dict):
    url = f"{P.API}/{path}/"
    if params:
        url += "?" + urllib.parse.urlencode(params)
    cache.mkdir(parents=True, exist_ok=True)
    key = cache / (hashlib.sha256(url.encode()).hexdigest()[:24] + ".json")
    key.write_text(json.dumps(body))


DOCKET_FIELDS = "id,case_name,date_filed,docket_number,court"


@pytest.fixture
def seeded(tmp_path):
    cache = tmp_path / "cache"
    _seed(cache, "dockets",
          {"court": "ca9", "order_by": "-date_filed", "fields": DOCKET_FIELDS,
           "date_filed__gte": "2025-01-01"},
          {"count": 2, "next": None, "results": [
              {"id": 101, "case_name": "Roe v. Doe", "date_filed": "2025-06-01",
               "docket_number": "25-1234", "court": "ca9"},
              {"id": 102, "case_name": "Smith v. Jones", "date_filed": "2025-05-01",
               "docket_number": "25-9999", "court": "ca9"}]})
    _seed(cache, "attorneys", {"docket": 101, "filter_nested_results": "true"},
          {"results": [
              {"name": "Stephen W Manning", "email": "stephen@innovationlawlab.org",
               "phone": "503-922-3042",
               "contact_raw": "Innovation Law Lab\n333 SW 5th Ave.\nPortland, OR 97204",
               "parties_represented": [{"role": "Attorney for Appellant"}]},
              {"name": "Stanley Young", "email": "syoung@cov.com", "phone": "",
               "contact_raw": "Covington & Burling LLP\n850 Tenth St NW\n"
                              "Washington, DC 20001",
               "parties_represented": [{"role": "Attorney for Appellee"}]}]})
    _seed(cache, "attorneys", {"docket": 102, "filter_nested_results": "true"},
          {"results": [
              # same attorney again: must not double up
              {"name": "Stephen W Manning", "email": "stephen@innovationlawlab.org",
               "phone": "503-922-3042",
               "contact_raw": "Innovation Law Lab\n333 SW 5th Ave.\nPortland, OR 97204",
               "parties_represented": [{"role": "Attorney for Appellant"}]},
              {"name": "", "email": "nameless@example.com", "contact_raw": ""}]})
    return cache


def _run(cache, tmp_path, extra=()):
    out = tmp_path / "leads.csv"
    P.main(["--court", "ca9", "--since", "2025-01-01", "--max-dockets", "10",
            "--token", "fake-token", "--cache", str(cache), "--out", str(out),
            *extra])
    import csv
    with out.open() as fh:
        return list(csv.DictReader(fh)), out


def test_a_full_run_dedupes_and_writes_the_csv(seeded, tmp_path):
    rows, out = _run(seeded, tmp_path)
    by_name = {r["name"]: r for r in rows}
    assert set(by_name) == {"Stephen W Manning", "Stanley Young"}   # no blank name
    assert len(rows) == 2                                           # deduped
    m = by_name["Stephen W Manning"]
    assert m["firm"] == "Innovation Law Lab"
    assert m["email"] == "stephen@innovationlawlab.org"
    assert m["roles"] == "Attorney for Appellant"
    assert m["case_name"] == "Roe v. Doe"          # first sighting is kept
    assert "333 SW 5th Ave." in m["contact_raw"]   # raw kept for checking


def test_the_state_filter_keeps_only_that_states_addresses(seeded, tmp_path):
    rows, _ = _run(seeded, tmp_path, ["--state", "OR"])
    assert [r["name"] for r in rows] == ["Stephen W Manning"]


def test_a_second_run_adds_to_the_csv_without_losing_the_first(seeded, tmp_path):
    _run(seeded, tmp_path)
    rows, out = _run(seeded, tmp_path)          # dockets already checkpointed
    assert len(rows) == 2
    assert (seeded / "done-ca9.json").exists()
    assert json.loads((seeded / "done-ca9.json").read_text()) == [101, 102]


def test_a_cached_run_spends_no_request_budget(seeded, tmp_path):
    _run(seeded, tmp_path)
    assert P.Budget(seeded / "budget.json").remaining_today() == P.PER_DAY


def test_it_refuses_to_start_without_a_token(tmp_path, monkeypatch):
    monkeypatch.delenv("COURTLISTENER_TOKEN", raising=False)
    with pytest.raises(SystemExit) as e:
        P.main(["--court", "ca9", "--out", str(tmp_path / "x.csv")])
    assert "courtlistener.com/profile/api" in str(e.value)


def test_pagination_follows_the_next_link_across_page_numbered_pages(tmp_path):
    """Ordering by date_filed rules out cursor pagination, so the API returns
    `?page=2` links. Following `next` verbatim is the only thing that works
    for both schemes; parsing for a `cursor` parameter finds none and would
    silently truncate the run to one page."""
    cache = tmp_path / "cache"
    page2 = (f"{P.API}/dockets/?court=ca9&order_by=-date_filed"
             f"&fields={DOCKET_FIELDS}&date_filed__gte=2025-01-01&page=2")
    _seed(cache, "dockets",
          {"court": "ca9", "order_by": "-date_filed", "fields": DOCKET_FIELDS,
           "date_filed__gte": "2025-01-01"},
          {"count": 2, "next": page2, "results": [
              {"id": 201, "case_name": "First v. Case", "date_filed": "2025-06-01",
               "docket_number": "25-1", "court": "ca9"}]})
    # seed the second page under the exact URL the API handed back
    key = hashlib.sha256(page2.encode()).hexdigest()[:24] + ".json"
    (cache / key).write_text(json.dumps(
        {"count": 2, "next": None, "results": [
            {"id": 202, "case_name": "Second v. Case", "date_filed": "2025-05-01",
             "docket_number": "25-2", "court": "ca9"}]}))
    for did, who in ((201, "Alpha"), (202, "Beta")):
        _seed(cache, "attorneys", {"docket": did, "filter_nested_results": "true"},
              {"results": [{"name": f"{who} Counsel",
                            "email": f"{who.lower()}@firm.com", "phone": "",
                            "contact_raw": f"{who} Law LLP\n1 Main St\n"
                                           f"Portland, OR 97204",
                            "parties_represented": []}]})
    rows, _ = _run(cache, tmp_path)
    # both pages were walked
    assert sorted(r["name"] for r in rows) == ["Alpha Counsel", "Beta Counsel"]


def test_max_dockets_stops_the_walk_mid_page(seeded, tmp_path):
    out = tmp_path / "one.csv"
    P.main(["--court", "ca9", "--since", "2025-01-01", "--max-dockets", "1",
            "--token", "fake", "--cache", str(seeded), "--out", str(out)])
    import csv
    with out.open() as fh:
        rows = list(csv.DictReader(fh))
    assert {r["case_name"] for r in rows} == {"Roe v. Doe"}
    assert json.loads((seeded / "done-ca9.json").read_text()) == [101]

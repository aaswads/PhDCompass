"""Descriptive screening trajectories and retention of newly imported jobs.

Only research labels and aggregate counts reach the profile. Source filenames,
website addresses, search prompts, explanations and original job IDs stay local.
"""
from collections import Counter, defaultdict
from math import sqrt
import json
import re

MIN_SAMPLES = 5


def _screen(votes):
    # Decision.kind is the latest effective screening decision for one job.
    # Neither comparison corrections nor imported application states are votes.
    counts = Counter(v.kind for v in votes if v.evaluated)
    kept = counts["keep"] + counts["favorite"]
    return dict(evaluated=kept + counts["reject"], kept=kept, favorites=counts["favorite"])


def _point(rid, votes):
    """95% Wilson interval for the proportion kept, never an interval on delta."""
    n = sum(votes.values())
    k = votes["keep"] + votes["favorite"]
    point = dict(round_id=rid, samples=n, kept=k, favorites=votes["favorite"],
                 rate=None, low=None, high=None)
    if n >= MIN_SAMPLES:
        p, z = k / n, 1.959963984540054
        center = (k + z*z / 2) / (n + z*z)
        half = z * sqrt(k * (1 - p) + z*z / 4) / (n + z*z)
        point.update(rate=p, low=center-half if k else 0.0, high=center+half if k < n else 1.0)
    return point


def _change(key, counts):
    points = [_point(rid, votes) for rid, votes in sorted(counts.items())]
    tag = dict(dimension=key[0], name=key[1], points=points, direction="insufficient",
               from_round=None, to_round=None, delta=None)
    qualified = [p for p in points if p["rate"] is not None]
    if len(qualified) >= 2:
        a, b = qualified[-2:]
        direction = "uncertain"
        if a["high"] < b["low"]:
            direction = "up"
        elif b["high"] < a["low"]:
            direction = "down"
        tag.update(direction=direction, delta=b["rate"] - a["rate"],
                   from_round=a["round_id"], to_round=b["round_id"])
    return tag


def _trends(jobs, rounds, rows):
    from .preference import RESEARCH

    # Use the same current, manually corrected research tags as the main profile.
    # Do not include school, raw source text, URLs or unstructured tag dimensions.
    schools = {j.get("school", "").casefold() for j in jobs if j.get("school")}
    labels = {(r["dimension"], r["name"]) for r in rows
              if r["dimension"] in RESEARCH and r["name"].casefold() not in schools
              and not re.search(r"(?i)://|www\.|@|[\r\n]", r["name"])}
    memberships = {
        j["id"]: {(t["dimension"], t["name"]) for t in j.get("tags", ())} & labels
        for j in jobs
    }
    counts = defaultdict(lambda: defaultdict(Counter))
    summary = []
    for rid, decisions in sorted(rounds.items()):
        values = _screen(decisions.values())
        n = values["evaluated"]
        if not n:
            continue
        summary.append(dict(round_id=rid, **values,
                            rate=values["kept"] / n if n >= MIN_SAMPLES else None))
        for job_id, vote in decisions.items():
            for key in memberships.get(job_id, ()):
                kind = vote.direct(key[0])
                if kind:
                    counts[key][rid][kind] += 1
    tags = [_change(key, by_round) for key, by_round in counts.items()]
    order = {"up": 0, "down": 0, "uncertain": 1, "insufficient": 2}
    tags.sort(key=lambda tag: (order[tag["direction"]], -abs(tag["delta"] or 0),
                              -sum(p["samples"] for p in tag["points"]),
                              tag["dimension"], tag["name"]))
    return dict(min_samples=MIN_SAMPLES, rounds=summary, tags=tags)


def _cohorts(jobs, imports):
    """Recover initial membership even after later Excel updates change batch_id.

    In excel_import._commit every newly inserted job receives exactly its batch's
    timestamp. Updates change updated_at and batch_id, never created_at. Omit
    ambiguous matches instead of attributing feedback to the newest import.
    """
    stamps = defaultdict(list)
    for bid, row in imports.items():
        if row["report"]["new"]:
            stamps[row["created_at"]].append(bid)
    found = defaultdict(list)
    for job in jobs:
        possible = stamps.get(job.get("created_at"), [])
        if len(possible) == 1:
            bid = possible[0]
        else:
            bid = job.get("batch_id")
            # A pure insert batch gives an unambiguous fallback for legacy rows.
            if bid not in imports or imports[bid]["report"].get("updated") or (possible and bid not in possible):
                continue
        found[bid].append(job["id"])
    return {bid: ids for bid, ids in found.items() if len(ids) <= imports[bid]["report"]["new"]}


def _rates(counts):
    n = counts["evaluated"]
    return dict(**counts, sufficient=n >= MIN_SAMPLES,
                rate=counts["kept"] / n if n else None,
                favorite_rate=counts["favorites"] / n if n else None)


def _batches(db, jobs, history):
    imports = {
        b["id"]: dict(filename=b["filename"], created_at=b["created_at"],
                      report=json.loads(b["report"]))
        for b in db.execute("""SELECT id,filename,created_at,report FROM batches
                              WHERE json_type(report,'$.new')='integer'
                              AND json_type(report,'$.total')='integer' ORDER BY id""")
    }
    cohorts = _cohorts(jobs, imports)
    items, totals = [], defaultdict(Counter)

    def add(source, stamp, bid, returned, new, duplicate, updated=0, expired=0):
        ids = cohorts.get(bid, ())
        counts = dict(runs=1, returned=returned, new=new, duplicate=duplicate, updated=updated,
                      review=max(0, returned-new-duplicate-updated-expired), expired=expired,
                      tracked=len(ids), **_screen(history[i] for i in ids if i in history))
        totals[source].update(counts)
        day = stamp[:10] if re.match(r"^\d{4}-\d\d-\d\d", stamp) else ""
        items.append((stamp, dict(source=source, batch_id=bid, day=day, **_rates(counts))))

    # One Codex result has zero or one matching import. The downloaded sheet can
    # subsequently be imported manually, so never claim all same-name batches.
    matched = set()
    for run in db.execute("""
            SELECT batch,created_at,items,imported_indices FROM pool_runs
            WHERE status IN ('imported','empty') ORDER BY rowid"""):
        records = json.loads(run["items"])
        selected = set(json.loads(run["imported_indices"]))
        statuses = Counter(row["status"] for row in records)
        bid = None
        if selected:
            bid = next((i for i, b in imports.items()
                        if b["filename"] == run["batch"] + ".xlsx"
                        and b["report"]["new"] == len(selected)), None)
            if bid is not None:
                matched.add(bid)
        # Count final candidate rows, never the requested target or search calls.
        # Legacy runs may have offered more valid rows than the user imported.
        add("Codex", run["created_at"], bid, len(records), len(selected),
            statuses["duplicate"], expired=statuses["expired"])
    for bid, batch in imports.items():
        if bid in matched:
            continue
        report = batch["report"]
        add("Excel", batch["created_at"], bid, report["total"], report["new"],
            report.get("duplicate", 0), updated=report.get("updated", 0))
    sources = [dict(source=source, **_rates(counts))
               for source, counts in sorted(totals.items())]
    items.sort(key=lambda pair: pair[0], reverse=True)
    return dict(sources=sources, items=[row for _, row in items])


def analyze(db, jobs, history, rounds, rows):
    return dict(trends=_trends(jobs, rounds, rows), batches=_batches(db, jobs, history))

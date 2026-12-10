"""Is the organisation's runner pool really separate from Wuber's?

  python separation-test.py ORG            (or: python separation-test.py --org-file FILE)

Starts the "dummy" workflow in ORG/garage (25 jobs that wait three minutes) and, while they run, reads
WuberAddon/wuber's jobs every 15 seconds. It only READS WuberAddon: every call there is a list or a GET.
"""
import argparse
import datetime
import json
import subprocess
import sys
import time

WUBER = "WuberAddon/wuber"
JOBS = 25
START_WITHIN_S = 90      # "within about a minute", with room for GitHub's own few seconds
WUBER_WAIT_OK_S = 60     # a Wuber job that waits longer than this counts as queued
WATCH_S = 420
EVERY_S = 15


def gh(*args):
    p = subprocess.run(["gh"] + list(args), capture_output=True, encoding="utf-8", errors="replace", timeout=120,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if p.returncode:
        raise RuntimeError("gh %s: %s" % (" ".join(args[:3]), p.stderr.strip()[-300:]))
    return p.stdout


def when(text):
    return datetime.datetime.fromisoformat(text.replace("Z", "+00:00"))


def run_jobs(repo, run_id):
    return json.loads(gh("api", "--method", "GET", "repos/%s/actions/runs/%s/jobs?per_page=100" % (repo, run_id)))["jobs"]


def wuber_snapshot(now):
    """(jobs running, jobs queued, longest wait in seconds of a queued job)."""
    runs = json.loads(gh("run", "list", "-R", WUBER, "-L", "50", "--json", "databaseId,status"))
    running, queued, longest = 0, 0, 0
    for r in runs:
        if r["status"] == "completed":
            continue
        for j in run_jobs(WUBER, r["databaseId"]):
            if j["status"] == "in_progress":
                running += 1
            elif j["status"] == "queued":
                queued += 1
                longest = max(longest, (now - when(j["created_at"])).total_seconds())
    return running, queued, longest


def judge(start_delays, samples):
    """start_delays: seconds from the request to each org job's start. samples: wuber_snapshot results.
    -> (passed, lines)."""
    quick = [d for d in start_delays if d <= START_WITHIN_S]
    most_running = max((s[0] for s in samples), default=0)
    worst_wait = max((s[2] for s in samples), default=0)
    lines = ["organisation jobs started within %d s: %d of %d (slowest start: %s)" % (
        START_WITHIN_S, len(quick), JOBS, "%d s" % max(start_delays) if start_delays else "none started"),
        "Wuber while we watched: up to %d jobs running, up to %d queued, longest wait %d s" % (
            most_running, max((s[1] for s in samples), default=0), worst_wait)]
    passed = len(quick) == JOBS and bool(samples) and worst_wait <= WUBER_WAIT_OK_S
    if passed and not most_running:
        lines.append("Note: Wuber was idle, so this shows the organisation's pool works, not that the two were busy together. "
                     "Run it again while a Wuber pull request is testing for the full proof.")
    lines.append("RESULT: %s" % ("PASS, separate pools" if passed else "FAIL"))
    return passed, lines


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("org", nargs="?")
    ap.add_argument("--org-file")
    a = ap.parse_args(argv)
    org = a.org
    if not org and a.org_file:
        with open(a.org_file, encoding="utf-8-sig") as fh:
            org = fh.read().strip()
    if not org or org.lower() == "wuberaddon" or "/" in org:
        ap.error("give the organisation's name (never WuberAddon)")
    repo = "%s/garage" % org
    samples = [wuber_snapshot(datetime.datetime.now(datetime.timezone.utc))]
    asked = datetime.datetime.now(datetime.timezone.utc)
    gh("workflow", "run", "dummy.yml", "-R", repo)
    print("asked %s for %d jobs; watching for up to %d minutes" % (repo, JOBS, WATCH_S // 60), flush=True)
    run_id, jobs, end = None, [], time.time() + WATCH_S
    while time.time() < end:
        time.sleep(EVERY_S)
        if run_id is None:
            for r in json.loads(gh("run", "list", "-R", repo, "--workflow", "dummy.yml", "-L", "5",
                                   "--json", "databaseId,createdAt")):
                if (when(r["createdAt"]) - asked).total_seconds() > -30:
                    run_id = r["databaseId"]
                    break
            if run_id is None:
                continue
        jobs = run_jobs(repo, run_id)
        samples.append(wuber_snapshot(datetime.datetime.now(datetime.timezone.utc)))
        started = [j for j in jobs if j["status"] != "queued"]
        print("organisation: %d of %d started | Wuber: %d running, %d queued" % (
            len(started), JOBS, samples[-1][0], samples[-1][1]), flush=True)
        if len(jobs) == JOBS and all(j["status"] == "completed" for j in jobs):
            break
    delays = [max(0, (when(j["started_at"]) - asked).total_seconds())
              for j in jobs if j["status"] != "queued" and j.get("started_at")]
    passed, lines = judge(delays, samples)
    print("\n".join(lines))
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())

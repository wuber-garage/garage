"""Keeps the garage loop alive. Runs hidden (pythonw), one copy, started at logon.

  pythonw -m driver.watchdog --config FILE

Every 30 s: when no pause or stop flag exists and the loop is not running (its run.lock is free), runs the settings'
"watchdog"."start" command. It also restarts "status_script" when "status_page" has not been written for 10 minutes.
It starts nothing while a flag exists, and it stops nothing.
"""
import argparse
import os
import subprocess
import sys
import time

from . import loop

EVERY = 30
START_GAP = 90        # a loop that dies at once is not started more often than this
PAGE_STALE = 600


def try_lock(path):
    """-> the open, locked file, or None when another process holds it."""
    import msvcrt
    fh = open(path, "a+")
    try:
        fh.seek(0)
        msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
    except OSError:
        fh.close()
        return None
    return fh


def loop_running(state_dir):
    """The loop holds a lock on run.lock for as long as it lives; Windows frees it however it dies."""
    fh = try_lock(os.path.join(state_dir, "run.lock"))
    if not fh:
        return True
    import msvcrt
    fh.seek(0)
    msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
    fh.close()
    return False


def spawn(cmd):
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0)
    subprocess.Popen(cmd, creationflags=flags, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL, close_fds=True)


class Watchdog:
    def __init__(self, cfg, start=spawn, running=None, clock=time.time, log=print):
        self.cfg, self.start, self.clock, self.log = cfg, start, clock, log
        self.running = running or (lambda: loop_running(cfg["state_dir"]))
        self.started_at = self.page_at = None

    def tick(self):
        """One look. -> what was started (a list of "loop" and "status")."""
        now, did = self.clock(), []
        opts = self.cfg.get("watchdog") or {}
        page = opts.get("status_page")
        if opts.get("status_script") and page and (self.page_at is None or now - self.page_at >= PAGE_STALE):
            if not os.path.exists(page) or now - os.path.getmtime(page) >= PAGE_STALE:
                self.page_at = now
                self.start([sys.executable, opts["status_script"]])
                did.append("status")
        if loop.paused(self.cfg) or not opts.get("start") or self.running():
            return did
        if self.started_at is not None and now - self.started_at < START_GAP:
            return did
        self.started_at = now
        self.log("the loop is not running: starting it")
        self.start(opts["start"])
        did.append("loop")
        return did


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", required=True)
    a = ap.parse_args(argv)
    loop.lower_priority()
    cfg = loop.load_config(a.config)
    os.makedirs(cfg["state_dir"], exist_ok=True)
    lock = try_lock(os.path.join(cfg["state_dir"], "watchdog.lock"))
    if not lock:
        return 0  # one copy only

    def log(msg):
        with open(os.path.join(cfg["state_dir"], "watchdog.log"), "a", encoding="utf-8") as fh:
            fh.write("%s %s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), msg))

    log("watching")
    dog = Watchdog(cfg, log=log)
    while True:
        try:
            dog.cfg = loop.load_config(a.config)
            dog.tick()
        except Exception as e:
            log("error: %s" % e)
        time.sleep(EVERY)


if __name__ == "__main__":
    sys.exit(main())

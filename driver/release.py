"""The pin follows Wuber's published releases. Everything here only READS WuberAddon/wuber.

The pin is goals.json's "wuber_commit"; "wuber_release" names the release it came from. It moves only to the commit of
the latest published release, and only forward (the old pin is an ancestor of it). Merges to Wuber's main never move it.
"""
import json
import os
import re
import shutil
import tarfile
import tempfile

WUBER = "WuberAddon/wuber"
WUBER_URL = "https://github.com/WuberAddon/wuber.git"


def release_name(tag):
    return tag[1:] if re.match(r"v\d", tag) else tag


def latest(run):
    """-> {"name", "tag", "commit"} of the latest published release, or None when GitHub gives no clear answer."""
    code, out, _ = run(["gh", "release", "view", "-R", WUBER, "--json", "tagName,publishedAt"])
    if code:
        return None
    try:
        tag = json.loads(out)["tagName"]
    except (ValueError, KeyError, TypeError):
        return None
    if not re.fullmatch(r"[A-Za-z0-9._-]{1,60}", tag or ""):
        return None
    code, out, _ = run(["gh", "api", "repos/%s/commits/%s" % (WUBER, tag), "--jq", ".sha"])
    sha = out.strip()
    if code or not re.fullmatch(r"[0-9a-f]{40}", sha):
        return None
    return {"name": release_name(tag), "tag": tag, "commit": sha}


def is_newer(run, pin, commit):
    """True only when the pin is an ancestor of commit."""
    code, out, _ = run(["gh", "api", "repos/%s/compare/%s...%s" % (WUBER, pin, commit), "--jq", ".status"])
    return code == 0 and out.strip() == "ahead"


def move_goals_text(text, commit, name):
    """goals.json with the new commit and release name; nothing else changes."""
    text = re.sub(r'\n[ \t]*"wuber_release"\s*:\s*"[^"]*",', "", text)
    new, n = re.subn(r'([ \t]*)"wuber_commit"(\s*):(\s*)"[^"]*"',
                     lambda m: '%s"wuber_commit": "%s",\n%s"wuber_release": %s' % (m.group(1), commit, m.group(1),
                                                                                 json.dumps(name)), text, count=1)
    if n != 1 or json.loads(new)["wuber_commit"] != commit:
        raise ValueError("cannot move the pin in goals.json")
    return new


def fetch_source(run, state_dir, commit):
    """A read-only copy of Wuber at commit under state_dir/source/<commit>. -> its path, or None."""
    dest = os.path.join(state_dir, "source", commit)
    if os.path.isdir(dest):
        return dest
    bare = os.path.join(state_dir, "wuber.git")
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    if not os.path.isdir(bare) and run(["git", "init", "--bare", "-q", bare])[0]:
        return None
    if run(["git", "-C", bare, "fetch", "--no-tags", "--depth", "1", WUBER_URL, commit], timeout=600)[0]:
        return None
    tmp = tempfile.mkdtemp(dir=os.path.dirname(dest), prefix="new-")
    tar = tmp + ".tar"
    if run(["git", "-C", bare, "archive", "--format=tar", "-o", tar, commit], timeout=600)[0]:
        return None
    with tarfile.open(tar) as fh:
        fh.extractall(tmp, filter="data") if hasattr(tarfile, "data_filter") else fh.extractall(tmp)
    os.replace(tmp, dest)
    shutil.move(tar, os.path.join(state_dir, "source", commit + ".tar.done"))
    return dest

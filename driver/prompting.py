"""Builds the prompt for the coding agent. Only files of the source copy (or its winners/) may go into it."""
import os
import re

# folder names that never go to an agent, wherever they are (a name that starts with one counts too)
NEVER = ("secrets", "wuber-private")


class Refused(Exception):
    """A path that must not be sent to the agent."""


def safe_path(root, rel):
    """The full path of rel inside root, or Refused."""
    parts = rel.replace("\\", "/").split("/")
    if os.path.isabs(rel) or ":" in rel or not parts[0] or ".." in parts:
        raise Refused("not a path inside the source copy: %s" % rel)
    base = os.path.realpath(root)
    full = os.path.realpath(os.path.join(base, rel))
    try:
        inside = os.path.commonpath([os.path.normcase(base), os.path.normcase(full)]) == os.path.normcase(base)
    except ValueError:  # another drive
        inside = False
    if not inside:
        raise Refused("outside the source copy: %s" % rel)
    for part in full.replace("\\", "/").lower().split("/"):
        if part.startswith(NEVER):
            raise Refused("never sent to an agent: %s" % rel)
    return full


def current_text(repo, source_tree, rel):
    """The file's best version so far: winners/ if it has one, else the pinned source."""
    path = safe_path(source_tree, rel)  # checked first, also when a winner is used
    winners = os.path.join(repo, "winners")
    if os.path.exists(os.path.join(winners, rel)):
        path = safe_path(winners, rel)
    with open(path, "rb") as fh:
        return fh.read().decode("utf-8", "surrogateescape").replace("\r\n", "\n")


HOT_HEAD = "Measured in the fake game (driver and rider sessions, per simulated minute), where this file calls the game most:"


LEADS_HEAD = ("Leads for this file, from a performance report on a newer version of the addon (find the function by name: "
              "line numbers there differ; a lead counts only where it keeps every rule above):")


_EITHER = re.compile(r"<!-- tests exact -->\n(.*?)<!-- tests listed -->\n(.*?)<!-- end -->\n", re.S)


def page_for(text, listed=False):
    """A prompt page may word a part twice: the lines between "<!-- tests exact -->" and "<!-- tests listed -->" go to
    the agent while every test must pass unchanged, the lines from there to "<!-- end -->" when the goal lists tests
    to update (scorer/moved.py). The marker lines never go out."""
    return _EITHER.sub(lambda m: m.group(2 if listed else 1), text)


def build_prompt(repo, source_tree, rel, ideas=(), page="prompt.md", hot=(), hot_head=HOT_HEAD, listed=False, leads=()):
    """-> (prompt, the target file's text). page: the goal's instructions (a file of this repository);
    hot: lines naming the file's measured hot spots (goal 2) or failure kinds (goal 3), put before the file under
    hot_head; listed: the goal lists tests to update (page_for)."""
    source = current_text(repo, source_tree, rel)
    if os.path.basename(page) != page or not page.endswith(".md"):
        raise Refused("not a prompt page of this repository: %s" % page)
    with open(os.path.join(repo, page), encoding="utf-8") as fh:
        text = page_for(fh.read(), listed)
    tried = "".join("- %s\n" % i for i in list(ideas)[-5:])
    measured = ""
    if hot:
        measured = "%s\n%s\n" % (hot_head, "".join("%s\n" % h for h in hot))
    if leads:
        measured += "%s\n%s\n" % (LEADS_HEAD, "".join("- %s\n" % h for h in leads))
    prompt = "%s\n\nTarget file: %s\n%s%s\nThe file as it is now:\n\n%s\n\nSuggest one change, in the answer format above.\n" % (
        text, rel, measured, "Already tried on this file (do not repeat):\n" + tried if tried else "", source)
    return prompt, source

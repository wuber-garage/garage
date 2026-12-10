"""Reads the coding agent's answer: one IDEA line, one FILE line, OLD/NEW blocks."""


def occurrences(text, sub):
    """How often sub occurs, overlapping matches counted, stopping at 2."""
    n, at = 0, text.find(sub)
    while at >= 0 and n < 2:
        n += 1
        at = text.find(sub, at + 1)
    return n


def norm_target(p):
    p = p.strip().strip("`").replace("\\", "/")
    while p.startswith("./"):
        p = p[2:]
    return p.lower()


def parse_answer(text, target, source):
    """-> (idea, edits, refused). source is the target file's text. Any problem refuses the whole answer."""
    idea, file_now, edits, refused = "", None, [], []
    lines = text.replace("\r\n", "\n").split("\n")
    i = 0
    while i < len(lines):
        line = lines[i]
        if line.startswith("IDEA:"):
            idea = line[5:].strip()
        elif line.startswith("FILE:"):
            file_now = line[5:].strip()
            if norm_target(file_now) != norm_target(target):
                refused.append("answer: edit for another file: %s" % file_now[:200])
        elif line.rstrip() == "<<<<<<< OLD":
            old, new, part = [], [], 0
            i += 1
            while i < len(lines):
                if part == 0 and lines[i].rstrip() == "=======":
                    part = 1
                elif part == 1 and lines[i].rstrip() == ">>>>>>> NEW":
                    part = 2
                    break
                elif lines[i].rstrip() == "<<<<<<< OLD":
                    break
                else:
                    (old if part == 0 else new).append(lines[i])
                i += 1
            if part != 2:
                return idea, [], refused + ["answer: unfinished edit block"]
            if file_now is None:
                refused.append("answer: edit block without a FILE line")
            edits.append(["\n".join(old), "\n".join(new)])
        i += 1
    if not edits:
        if idea.lower().rstrip(".") == "none":
            return idea, [], refused + ["none: the helper found nothing to change"]
        return idea, [], refused + ["answer: no edit block"]
    if not idea:
        refused.append("answer: no IDEA line")
    if "\r\n" in source:
        edits = [[o.replace("\n", "\r\n"), n.replace("\n", "\r\n")] for o, n in edits]
    work = source
    for k, (old, new) in enumerate(edits, 1):
        if not old.strip():
            refused.append("answer: edit %d has an empty old text" % k)
            continue
        if old == new:
            refused.append("answer: edit %d changes nothing" % k)
        before, now = occurrences(source, old), occurrences(work, old)
        if before != 1 or now != 1:
            n = before if before != 1 else now
            refused.append("answer: edit %d old text found %s" % (k, "0 times" if n == 0 else "more than once"))
            continue
        work = work.replace(old, new, 1)
    return idea, ([] if refused else edits), refused

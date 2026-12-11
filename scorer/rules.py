"""Rules on a change: one file, small, no banned words, no player text. Pure Python, runs on both ends."""
import difflib
import hashlib
import re


class Refused(Exception):
    """The try fails this step."""


# ---------------------------------------------------------------- the change

_LUA_TOKEN = re.compile(
    r"""(?P<longcomment>--\[(?P<c>=*)\[.*?\](?P=c)\])
      |(?P<comment>--[^\n]*)
      |(?P<longstring>\[(?P<s>=*)\[.*?\](?P=s)\])
      |(?P<string>"(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*')
      |(?P<name>[A-Za-z_]\w*)
      |(?P<number>\d[\w.]*)
      |(?P<space>\s+)
      |(?P<op>\.\.\.|\.\.|==|~=|<=|>=|.)""", re.S | re.X)

_TEXT_CALLS = {"L", "Lf", "LC", "Plural", "LWords"}


def _tokens(text):
    """Lua tokens without comments and spacing: [(kind, text)]."""
    out = []
    for m in _LUA_TOKEN.finditer(text):
        kind = next(k for k in ("longcomment", "comment", "longstring", "string", "name", "number", "space", "op") if m.group(k) is not None)
        if kind not in ("longcomment", "comment", "space"):
            out.append((kind, m.group(0)))
    return out


def _string_value(kind, raw):
    if kind == "longstring":
        n = raw.index("[", 1) + 1
        return raw[n:-n]
    return raw[1:-1]


def _player_texts(tokens):
    """(keys given to the language functions, strings that read like a sentence)."""
    keys, sentences = set(), set()
    for i, (kind, raw) in enumerate(tokens):
        if kind in ("string", "longstring"):
            v = _string_value(kind, raw)
            if re.search(r"[^\W\d_]{2}", v) and re.search(r"\S\s+\S", v):
                sentences.add(v)
        if kind != "name" or raw not in _TEXT_CALLS or i + 1 >= len(tokens):
            continue
        nkind, nraw = tokens[i + 1]
        if nkind in ("string", "longstring"):
            keys.add(_string_value(nkind, nraw))
        elif nraw in ("[", "(", "{"):
            depth = 0
            for k, r in tokens[i + 1:]:
                if r in ("[", "(", "{"):
                    depth += 1
                elif r in ("]", ")", "}"):
                    depth -= 1
                    if depth == 0:
                        break
                elif k in ("string", "longstring"):
                    keys.add(_string_value(k, r))
    return keys, sentences


def _banned_pattern(token):
    parts = [re.escape(p) for p in token.split(".")]
    pat = r"\s*\.\s*".join(parts)
    pat = r"(?<![A-Za-z0-9_])" + pat
    if not token.endswith("."):
        pat += r"(?![A-Za-z0-9_])"
    return re.compile(pat)


def apply_edits(text, edits):
    """Each old text must be found exactly once. Keeps the file's line endings."""
    if not edits:
        raise Refused("no edit blocks")
    crlf = "\r\n" in text
    for n, edit in enumerate(edits, 1):
        if not (isinstance(edit, (list, tuple)) and len(edit) == 2 and all(isinstance(x, str) for x in edit)):
            raise Refused("edit %d is not an [old, new] pair" % n)
        old, new = (x.replace("\r\n", "\n") for x in edit)
        if crlf:
            old, new = old.replace("\n", "\r\n"), new.replace("\n", "\r\n")
        if not old:
            raise Refused("edit %d has an empty old text" % n)
        first = text.find(old)
        if first < 0:
            raise Refused("edit %d: old text not found" % n)
        if text.find(old, first + 1) >= 0:
            raise Refused("edit %d: old text found more than once" % n)
        text = text[:first] + new + text[first + len(old):]
    return text


def change_checksum(target, new_text):
    body = "\n".join(line.rstrip() for line in new_text.splitlines())
    return hashlib.sha256((target + "\0" + body).encode("utf-8", "surrogateescape")).hexdigest()


def _line_changes(old_text, new_text):
    a, b = old_text.splitlines(), new_text.splitlines()
    added, removed = [], 0
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if tag != "equal":
            added.extend(b[j1:j2])
            removed += i2 - i1
    return added, removed


def check_rules(old_text, new_text, added_so_far, rules):
    """Step 3. Returns [added, removed] or raises Refused."""
    added, removed = _line_changes(old_text, new_text)
    lines = [len(added), removed]
    joined = "\n".join(added)
    for token in rules["banned_tokens_in_added_lines"]:
        if _banned_pattern(token).search(joined):
            e = Refused("banned word in an added line: %s" % token)
            e.lines = lines
            raise e

    def refuse(why):
        e = Refused(why)
        e.lines = lines
        raise e

    net = len(added) - removed
    if net > rules["max_added_lines_net_per_try"]:
        refuse("%d added lines, at most %d a try" % (net, rules["max_added_lines_net_per_try"]))
    if added_so_far + net > rules["max_added_lines_net_per_file_per_run"]:
        refuse("%d added lines on this file over the run, at most %d" % (added_so_far + net, rules["max_added_lines_net_per_file_per_run"]))
    old_t, new_t = _tokens(old_text), _tokens(new_text)
    if old_t == new_t:
        refuse("only comments or spacing changed")
    if not rules.get("no_new_or_changed_player_text", True):
        return lines  # (a visible goal) its own rule on texts: scorer/words.py text_rule
    old_keys, old_sent = _player_texts(old_t)
    new_keys, new_sent = _player_texts(new_t)
    fresh = sorted((new_keys - old_keys) | (new_sent - old_sent))
    if fresh:
        refuse("new or changed player text: %r" % fresh[0][:80])
    return lines



def _counts(out):
    """The last 'N passed, M failed[, P pending][, S skipped]' of a run, or None."""
    found = None
    for m in re.finditer(r"(\d+) passed, (\d+) failed(?:, (\d+) pending)?(?:, (\d+) skipped)?", out):
        found = {"passed": int(m.group(1)), "failed": int(m.group(2)),
                 "pending": int(m.group(3) or 0), "skipped": int(m.group(4) or 0)}
    return found


def _records(data):
    """The transcript's records [(test id, bytes)], split the way tests/lib/shard.lua does."""
    if not data:
        return []
    chunks = data.split(b"\n=== ")
    recs = []
    for i, c in enumerate(chunks):
        rec = (b"=== " if i else b"") + c + (b"\n" if i < len(chunks) - 1 else b"")
        head = rec.split(b"\n", 1)[0][4:].decode("utf-8", "replace")
        recs.append((head[:-9] if head.endswith(" (FAILED)") else head, rec))
    return recs


def _same_transcript(a_path, b_path, unstable):
    try:
        a, b = _read(a_path), _read(b_path)
    except OSError:
        return False
    if a == b:
        return True
    if not unstable:
        return False
    return [r for r in _records(a) if r[0] not in unstable] == [r for r in _records(b) if r[0] not in unstable]



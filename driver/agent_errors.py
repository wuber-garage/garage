"""What went wrong with the Pi agent on Google's AI Ultra pilot, read from its output."""
import re

BURST = "burst"              # the 1-minute limit: wait and try again
QUOTA = "quota"              # the monthly allowance is used up: stop
SIGNIN = "signin"            # the sign-in expired: stop
UNSUPPORTED = "unsupported"  # this request is not accepted: skip the variant

SHORT_RETRY_SECONDS = 300
UNITS = {"ms": 0.001, "s": 1, "m": 60, "h": 3600, "d": 86400}


def retry_seconds(text):
    """The wait the message asks for ("retry in 37s", "retryDelay": "2h"), or None."""
    m = re.search(r"(?:retry|try again|reset)[^0-9\n]{0,30}?(\d+(?:\.\d+)?)\s*(ms|s|m|h|d)", text)
    return float(m.group(1)) * UNITS[m.group(2)] if m else None


def classify(code, out, err):
    """BURST, QUOTA, SIGNIN, UNSUPPORTED or None (an answer, or some other failure)."""
    if code == 0 and out.strip():
        return None
    # stdout may hold half an answer full of Lua words such as PLAYER_LOGIN: read it only if stderr is empty
    text = (err.strip() or out.strip()).lower()
    if re.search(r"invalid_grant|invalid_dpop_proof|\breconnect|\b(?:re-?)?log[ -]?in\b|/login\b", text):
        return SIGNIN
    limited = re.search(r"\b429\b|\brate\b|rate[ _-]?limit|resource[ _]?(?:has been )?exhausted", text)
    if limited:
        if re.search(r"monthly|allowance|per month", text):
            return QUOTA
        wait = retry_seconds(text)
        if wait is not None and wait <= SHORT_RETRY_SECONDS or re.search(r"per[ _-]?minute", text):
            return BURST  # Google's burst message also says "check quota"
        return QUOTA if "quota" in text else BURST
    if re.search(r"\b40[03]\b", text) and re.search(r"unsupported|not supported", text):
        return UNSUPPORTED
    return None

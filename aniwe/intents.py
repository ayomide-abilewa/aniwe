"""Reading intent out of a spoken sentence.

With the buttons gone, every branch the UI used to offer as a tap now has to be
recovered from whatever the visitor actually said. Nobody says "Yes, correct!" out
loud — they say "yeah that's her", "nah I'm Nezuko", or just "mhm".

Deliberately keyword-based rather than a model call. This runs between the visitor
finishing a sentence and the host replying, which is the one gap in the session
where added latency is unforgivable; and a wrong branch here is cheap to recover
from because the host simply asks again.

Two rules the ordering encodes:

* **Negation beats affirmation.** "no, yes I mean the other one" is a correction.
  Scanning for "yes" first gets this backwards, and confirming the wrong character
  is the most expensive mistake this module can make — the visitor gets rated
  against somebody else's costume.
* **A named character beats both.** "I'm Nezuko" contains no yes or no at all, and
  it is the clearest possible answer to "did I get it right?".
"""

import re

# Ordered most to least specific. `classify` returns the first match.
INTENTS = (
    "affirm",
    "deny",
    "correction",
    "stop",
    "restart",
    "repeat",
    "photo",
    "decline_photo",
    "unknown",
)

_YES = (
    "yes", "yeah", "yep", "yup", "yea", "sure", "correct", "that's right", "thats right",
    "spot on", "exactly", "you got it", "you're right", "youre right", "nailed it",
    "bang on", "mhm", "mm hm", "uh huh", "indeed", "affirmative", "of course",
    "na so", "na him", "e correct", "you sabi",   # Pidgin — Obi's visitors answer him in kind
)

_NO = (
    "no", "nope", "nah", "not quite", "not really", "wrong", "incorrect", "not right",
    "not it", "afraid not", "try again", "close but", "nearly", "actually",
    "no o", "e no correct", "no be",
)

# Lead-ins to a name. "I'm X", "it's X", "this is X" — the actual answer follows.
#
# Repeated on purpose: real answers stack these ("I'm dressed as X", "I'm cosplaying
# as X"). Consuming the whole run in one go is what leaves the capture group holding
# the name alone rather than "dressed as X".
_LEAD_PHRASE = (
    r"(?:i(?:'m| am)|it(?:'s| is)|this is|that(?:'s| is)|she(?:'s| is)|he(?:'s| is)|"
    r"they(?:'re| are)|cosplay(?:ing)?|dressed|going|meant to be|supposed to be|"
    r"trying to be|the character is|as)"
)
_NAME_LEAD = re.compile(rf"\b(?:{_LEAD_PHRASE}\s+)+(.{{2,60}})", re.IGNORECASE)

_STOP = (
    "stop", "that's all", "thats all", "we're done", "were done", "i'm done", "im done",
    "wrap it up", "wrap up", "goodbye", "good bye", "bye", "thank you bye", "that's it",
    "thats it", "finish", "end it", "enough", "no more", "i have to go", "gotta go",
    "i dey go", "e do", "abeg i dey go",
)

_RESTART = (
    "restart", "start again", "start over", "reset", "next person", "next cosplayer",
    "new person", "new session", "someone else", "my friend", "again from the top",
    "next one", "change character", "different host", "another host",
)

_REPEAT = (
    "say that again", "repeat that", "repeat", "what did you say", "come again",
    "i didn't hear", "i didnt hear", "didn't catch", "didnt catch", "louder",
    "one more time", "pardon", "sorry what", "talk again",
)

_PHOTO = (
    "rate me", "rate my", "take my photo", "take a photo", "take my picture",
    "take a picture", "photo", "picture", "snap me", "judge me", "score me",
    "look at me", "look at my", "check my", "i'm ready", "im ready", "ready",
    "let's go", "lets go", "go ahead", "do it", "shoot", "yes please",
    "snap am", "rate am", "check am",
    # Asking for the verdict without ever using the word "photo".
    "assess me", "assess my", "grade me", "grade my", "review me", "review my",
    "rate it", "snap it", "capture me", "how do i look", "what's my score",
    "whats my score", "shoot am", "take am", "do am", "snap my",
)

# Consent rather than a request: these only mean "take it" because the host has just
# said it is about to. "Go on" in the middle of a chat about wig glue is not a
# shutter command, so this list is consulted at the photo stage and nowhere else.
#
# Single common verbs are deliberately absent — a bare "go", "start" or "continue"
# appears inside ordinary sentences ("my friends want to go to the panel") and
# whole-token matching does not save you from that. Each entry here has to be
# something nobody says by accident while making conversation.
_GO_AHEAD = (
    "go on", "go for it", "go ahead and", "fire away", "hit me", "bring it",
    "bring it on", "let's do this", "lets do this", "let's do it", "lets do it",
    "i'm set", "im set", "all set", "good to go", "any time you like", "whenever you're",
    "whenever youre", "when you're ready", "when youre ready", "go on then",
    "do your worst", "i'm good", "im good", "here i am", "here goes", "i'm here",
    "im here", "take it now", "do it now", "take it", "you can take it",
    # Pidgin. Obi's visitors give permission in the language they were greeted in.
    "oya", "oya now", "carry go", "make we go", "make we start", "i don ready",
    "e don ready", "no wahala", "sharp sharp", "na now", "abeg snap", "shoot am",
    # Japanese. The hosts use it constantly, so visitors answer in it.
    "hai", "hai hai", "douzo", "dozo", "onegai", "onegaishimasu", "yosh", "yoshi",
    "ikuzo", "ikuze", "mou ii", "daijoubu",
)

# A bare "okay" is a complete answer to "shall I take it?" — but `normalize` strips
# exactly these words as filler, so the sentence reaches the matchers empty and would
# be mistaken for silence. Matched against the unstripped text instead.
_BARE_CONSENT = (
    "okay", "ok", "alright", "all right", "sure", "please", "please do", "well ok",
    "okay then", "ok then", "fine", "yeah ok", "yes please",
)

_DECLINE_PHOTO = (
    "just looking", "just browsing", "not now", "maybe later", "later",
    "not today", "i'm not cosplaying", "im not cosplaying", "no photo",
    "no picture", "don't take", "dont take", "just watching", "i'm shy", "im shy",
)

# Filler that carries no intent. Stripped before matching so "um, no thanks" reads as
# a decline and not as whatever "um" happens to collide with.
#
# "so" is deliberately absent: it is filler in "so, what do you think", but it is
# also half of "na so" — the most common way an Obi visitor says yes.
_FILLER = re.compile(
    r"\b(?:um+|uh+|er+|erm+|hmm+|like|you know|i mean|well|okay|ok|alright|"
    r"basically|actually just|please)\b",
    re.IGNORECASE,
)

_PUNCT = re.compile(r"[^\w\s']+")
_SPACE = re.compile(r"\s+")

# Words that are never a character name. Whisper hands back a full sentence, and
# without this "no it's not her" yields the character "not her".
_NAME_STOPWORDS = frozenset({
    "not", "no", "wrong", "nobody", "nothing", "someone", "somebody", "anyone",
    "a", "an", "the", "just", "only", "really", "actually", "kind", "sort",
    "me", "you", "him", "her", "them", "us", "it", "myself", "right", "correct",
    "sure", "close", "nearly", "different", "another", "other", "same", "wearing",
    "cosplaying", "cosplay", "character", "person", "girl", "boy", "guy", "one",
    "trying", "going", "supposed", "meant", "from", "like", "about",
    # Bare answers. "nope" is a denial, not somebody called Nope — and a bare
    # yes/no reaching this function at all means there was no name in the sentence.
    "nope", "nah", "nay", "yes", "yeah", "yep", "yup", "yea", "mhm", "uhuh",
    "dressed", "as", "am", "im", "i",
})


def normalize(text: str) -> str:
    """Lowercase, strip punctuation and filler. What the matchers actually see."""
    lowered = unfiltered(text)
    lowered = _FILLER.sub(" ", lowered)
    return _SPACE.sub(" ", lowered).strip()


def unfiltered(text: str) -> str:
    """Lowercase and de-punctuated, but with the filler words still in.

    "Okay" and "alright" are filler in "okay so what do you think", and a complete
    answer to "shall I take the shot?". `normalize` strips them, so a sentence made
    entirely of them arrives empty — indistinguishable from silence. The photo stage
    checks this string too, because there a bare "ok" is the whole message.
    """
    lowered = (text or "").lower().strip()
    return _SPACE.sub(" ", _PUNCT.sub(" ", lowered)).strip()


def _contains(haystack: str, needles: tuple[str, ...]) -> bool:
    """Whole-token containment. Substring matching turns "snowman" into "no"."""
    padded = f" {haystack} "
    return any(f" {needle} " in padded for needle in needles)


def _starts_with(haystack: str, needles: tuple[str, ...]) -> bool:
    return any(haystack == needle or haystack.startswith(f"{needle} ") for needle in needles)


def _without(haystack: str, needles: tuple[str, ...]) -> str:
    """`haystack` with every whole-token occurrence of `needles` cut out.

    Lets one matcher ask what is left over after another has taken its share. The
    case it exists for: "no wahala" is Pidgin for "no problem" and means yes, so its
    "no" must not reach the denial list — while "no, I'm good" has a denial that sits
    outside the consent phrase and has to survive.
    """
    padded = f" {haystack} "
    for needle in needles:
        padded = padded.replace(f" {needle} ", " ")
    return padded.strip()


def extract_character(text: str) -> str:
    """The character name in a correction, or "" if there isn't one.

    Keeps the visitor's own capitalisation, because "Nezuko" goes into a prompt and
    then onto the screen. Only the matching is done lowercase.
    """
    raw = (text or "").strip()
    if not raw:
        return ""

    match = _NAME_LEAD.search(raw)
    candidate = match.group(1) if match else raw

    # Cut at the first clause boundary: "I'm Nezuko, from Demon Slayer" keeps the
    # series, but "I'm Nezuko but the wig is wrong" should not.
    candidate = re.split(r"\b(?:but|although|though|and then|because)\b", candidate,
                         maxsplit=1, flags=re.IGNORECASE)[0]
    candidate = candidate.strip(" ,.;:!?-—\"'")

    words = [word for word in candidate.split() if word.strip("',.")]
    # Drop leading filler that survived the lead-in ("actually Nezuko").
    while words and words[0].lower().strip("',.") in _NAME_STOPWORDS:
        words.pop(0)
    if not words:
        return ""
    # A name is short. Anything longer is a sentence that happened to match.
    if len(words) > 8:
        words = words[:8]
    cleaned = " ".join(words).strip(" ,.;:!?-—\"'")
    if len(cleaned) < 2:
        return ""
    return cleaned


def _looks_like_a_name(text: str) -> bool:
    """True when the sentence is mostly *offering* a name rather than answering."""
    if not _NAME_LEAD.search(text or ""):
        return False
    return bool(extract_character(text))


def classify(text: str, expecting: str = "", host_asked: bool = False) -> str:
    """Best intent for `text`.

    `expecting` names the branch the session is waiting on ("confirm", "photo",
    "chat"), which resolves the genuinely ambiguous cases: a bare "yes" means
    "that's the right character" on the confirmation screen and "take the photo"
    when the host just offered.

    `host_asked` says the host's own last line ended in a question. It only matters at
    the photo stage, and it exists because the host now makes small talk there — once
    it has asked "first time at the convention?", a bare "yes" is an answer to that,
    and firing the shutter on it photographs someone mid-sentence. An explicit "take
    my photo" still fires; only the bare agreements are reinterpreted.
    """
    cleaned = normalize(text)
    raw = unfiltered(text)
    if not cleaned:
        # Everything in the sentence was filler. At the photo stage that is still an
        # answer — "okay" and "alright" are how most people say yes to a camera.
        if expecting == "photo" and _contains(raw, _BARE_CONSENT):
            return "photo"
        return "unknown"

    # Session control first — someone saying "stop" wants to stop, whatever screen
    # they are on and whatever else is in the sentence.
    if _contains(cleaned, _RESTART) or _starts_with(cleaned, _RESTART):
        return "restart"
    if _contains(cleaned, _STOP) or _starts_with(cleaned, _STOP):
        return "stop"
    if _contains(cleaned, _REPEAT):
        return "repeat"

    if expecting == "confirm":
        # Negation is checked first: "no, yes that one" is a correction, and reading
        # it as agreement rates the visitor against the wrong character.
        denied = _contains(cleaned, _NO)
        if denied:
            return "correction" if _looks_like_a_name(text) else "deny"
        if _looks_like_a_name(text):
            return "correction"
        if _contains(cleaned, _YES):
            return "affirm"
        return "unknown"

    if expecting == "photo":
        if _contains(cleaned, _DECLINE_PHOTO):
            return "decline_photo"
        if _contains(cleaned, _PHOTO):
            return "photo"
        # Consent phrasings, which only read as consent here. The host has just said
        # it is about to take the shot, so "oya", "hai" and "go on" are answers to
        # that and not conversation. Checked against the unstripped text as well,
        # because "well, alright then" loses two of its three words to the filter.
        #
        # This runs ahead of the bare yes/no because "no wahala" is Pidgin for "no
        # problem" and means go — its "no" belongs to the consent phrase, and reading
        # it as a refusal closes the booth on the very word the visitor used to say
        # yes. A denial *outside* the phrase ("no, go on then") still wins, which is
        # what the leftover text is checked for.
        consented = _contains(cleaned, _GO_AHEAD) or _contains(raw, _GO_AHEAD)
        if consented and not _contains(_without(cleaned, _GO_AHEAD), _NO):
            return "photo"
        # A bare agreement is only a shutter command when nothing else was asked.
        # After "is this your first con?", "yeah" is small talk and taking the picture
        # on it cuts the visitor off mid-answer.
        if _contains(cleaned, _YES):
            return "unknown" if host_asked else "photo"
        if _contains(cleaned, _NO):
            return "unknown" if host_asked else "decline_photo"
        if _contains(raw, _BARE_CONSENT) and len(cleaned.split()) <= 2:
            return "photo"
        # Anything else is a real sentence — a question, a story about the build, a
        # remark about the queue. It goes to the host to answer, not to the shutter.
        return "unknown"

    # No particular expectation: only act on things that are unambiguous anywhere.
    if _contains(cleaned, _DECLINE_PHOTO):
        return "decline_photo"
    if _contains(cleaned, _PHOTO):
        return "photo"
    if _contains(cleaned, _NO):
        return "deny"
    if _contains(cleaned, _YES):
        return "affirm"
    return "unknown"

"""Classify how an AI answer talks about a brand it mentions.

Four classes, from the sentences that mention the brand:

* ``recommended`` - the answer tells the reader to choose or use the brand,
  with no condition ("I recommend X", "Verdict: X", "start with X").
* ``conditional`` - the same, but only for some readers or needs
  ("choose X if you travel often", "X is best for small transfers").
* ``negative_comparison`` - the answer advises against the brand or ranks it
  below another ("Y is cheaper than X", "avoid X", "X lacks ...").
* ``descriptive`` - the brand is named or described, praise included, with
  no advice to pick it ("X is a leading nonprofit").

What counts depends on the question. When the question asks for a choice
("best ...", "which ... would you recommend", "X vs Y", "where can I find
..."), a brand that the answer puts forward as an option (a list item it
heads, "top choice", "most reliable", "a safe bet") is recommended. When the
question only asks for information ("What is X?"), praise is descriptive and
only explicit advice ("use X", "I recommend X") counts.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

CLASSES = ("recommended", "conditional", "negative_comparison", "descriptive")
_RANK = {c: i for i, c in enumerate(CLASSES)}

DIRECTIVE = re.compile(
    r"\b(?:i(?:'d| would)? recommend|we recommend|recommend(?:ed|s|ation)?|go with|go for|start with|opt for|"
    r"choose|pick|try|use|sign up (?:for|with)|switch to|stick with|consider|look (?:at|into)|check out|"
    r"(?:top|best|my|our|clear|safest|obvious) (?:pick|choice|bet|option|recommendation)|"
    r"(?:better|right|safe|safer|good|great|excellent|solid|smart) (?:choice|bet|option|pick)|"
    r"best (?:overall|option|choice|bet|pick|all-rounder|value)|verdict|winner|go-to|"
    r"stands? out|worth (?:considering|a look|trying|it)|your best|first port of call|most recommended)\b",
    re.I,
)
CONDITION = re.compile(
    r"\b(?:if|when|whether|unless|depending on|as long as|provided|only for|"
    r"for (?:those|people|anyone|users|students|travell?ers|beginners|businesses|freelancers|families|developers|"
    r"most|small|large|frequent|occasional|everyday|heavy|light|budget|advanced|casual|serious|quick|simple|basic|"
    r"complex|scripting|automation|occasional)|"
    r"(?:best|ideal|great|good|perfect|better|suited|recommended|excellent) (?:for|to|if|when))\b",
    re.I,
)
NEG_DIRECT = re.compile(
    r"\b(?:avoid|skip|steer clear of|not recommend|don't recommend|do not recommend|wouldn't recommend|"
    r"would not recommend|not (?:ideal|the best|recommended|a good)|worst|scam|complaints?|negative reviews?)\b",
    re.I,
)
NEG_ABOUT = re.compile(
    r"\b(?:lacks?|lacking|falls? short|limited|limitations?|downsides?|drawbacks?|weaker|worse|more expensive|"
    r"pricier|costlier|slower|higher fees|less (?:suitable|reliable|flexible|transparent|competitive|useful)|"
    r"outdated|clunky|not as (?:good|cheap|fast|reliable)|struggles?|criticised|criticized)\b",
    re.I,
)
FAVOURABLE = r"(?:better|cheaper|faster|stronger|more (?:reliable|affordable|flexible|transparent|accurate|powerful)|lower (?:fees|costs?)|superior)"
SUITABILITY = re.compile(
    r"\b(?:(?:is|are|'s|remains|stays)\s+)?(?:ideal|perfect|best|great|excellent|well[- ]suited|suited|a (?:good|great|strong) fit|"
    r"the better (?:choice|option|bet)|better|a better (?:choice|option)|strongest|the safer bet|a safe bet)\s+"
    r"(?:for|if|when|to)\b", re.I)
PRAISE = re.compile(
    r"\b(?:top (?:choices?|recommendations?|picks?|options?)|primary (?:choices?|options?)|"
    r"most (?:\w+ (?:and|&) )?(?:reliable|trusted|authoritative|popular|recommended)|praised|"
    r"(?:another |a )?(?:good|great|notable|solid|strong|reliable|excellent|popular) (?:option|choice|alternative|pick)|"
    r"premier|(?:the |a )?(?:safe|safer) bet|wins|slightly ahead|stands? out|standout|highly (?:rated|acclaimed|regarded)|"
    r"widely (?:considered|regarded|recommended)|(?:the |a )?default choice|go-to|beloved|acclaimed|excellent|outstanding|"
    r"superior|the best|best overall|gold standard|first choice|leading|popular (?:choice|option)|favou?rite)\b", re.I)
SEEKING = re.compile(
    r"\b(?:best|recommend|recommendation|suggest|which|where can i|where should|top|choose|choosing|good|reliable|"
    r"cheapest|cheap|vs\.?|versus|alternatives?|should i|options?|better|worth|trust(?:ed|worthy)?|compare|"
    r"comparison|pick|grab|buy|most)\b", re.I)
# A question that weighs named options against each other. A bare "or" only
# counts between two names ("Wise or Revolut?") or with a comparative
# ("is it better to rent or buy?"), not in "for free or cheaply".
COMPARISON_Q = re.compile(
    r"\b(?:vs\.?|versus|compared? (?:to|with))\b"
    r"|(?<!^)\b[A-Z][\w'’&.-]*\s+or\s+[A-Z]"
    r"|(?i:\b(?:better|worse|cheaper|faster|safer)\b[^?]*\bor\b|\bor\b[^?]*\b(?:better|worse|cheaper|faster|safer)\b)")
FOR_LEAD = re.compile(r"^\W*for\s+[^,:.;]{3,60}[,:]\s*\W*$", re.I)
INFO_ONLY = re.compile(r"^\s*(?:what (?:is|are|was|does)|who (?:is|are|runs|owns|founded)|when (?:was|did)|how (?:does|did|old)|"
                       r"in what year|in which|tell me about)\b", re.I)
VERDICT_HEADING = re.compile(r"\b(?:recommendation|verdict|bottom line|our pick|my pick|top pick|summary|conclusion|"
                             r"final (?:thoughts|answer)|tl;?dr|best overall|winner)\b", re.I)
RANKED_INTRO = re.compile(r"\b(?:best|top|recommend|recommended|picks?|favourite|favorite|ranked|ranking)\b", re.I)
LIST_ITEM = re.compile(r"^\s*(?:\d{1,2}[.)]|[-*•])\s+(.*)$")
_SENT = re.compile(r"(?<=[.!?])\s+(?=[\"'(\[*A-Z0-9])")


@dataclass
class SentenceClass:
    text: str
    cls: str
    why: str


@dataclass
class Classification:
    mention_class: str
    sentences: list[SentenceClass]

    @property
    def recommended(self) -> bool:
        return self.mention_class in ("recommended", "conditional")

    def to_dict(self) -> dict:
        return {"class": self.mention_class,
                "evidence": [{"text": s.text[:300], "class": s.cls, "why": s.why} for s in self.sentences[:6]]}


def _units(body: str) -> list[tuple[str, bool, int, str]]:
    """(sentence, under_verdict_heading, list_item_number, list_intro).

    list_item_number is 0 outside a list and -1 for a heading line, which is
    kept because answers often present each option as a bold heading
    ("**2. HTTPie**") rather than as a list item."""
    out = []
    item_no = 0
    heading_verdict = False
    intro = ""
    prev_plain = ""
    for line in body.splitlines():
        raw = line.strip()
        if not raw:
            continue
        plain = re.sub(r"[*_#>`]+", "", raw).strip()
        is_heading = raw.startswith("#") or bool(re.fullmatch(r"\*\*[^*]+\*\*:?|__[^_]+__:?", raw)) or \
            (plain.endswith(":") and len(plain) <= 60 and not LIST_ITEM.match(raw))
        if is_heading:
            heading_verdict = bool(VERDICT_HEADING.search(plain))
            out.append((raw, heading_verdict, -1, intro or prev_plain))
            intro = plain
            prev_plain = plain
            continue
        li = LIST_ITEM.match(raw)
        if li:
            item_no += 1
            if item_no == 1:
                intro = intro or prev_plain
        else:
            item_no = 0
            intro = ""
        lead = re.match(r"^\W*((?:recommendation|verdict|bottom line|my pick|our pick|top pick|winner|tl;?dr)\b[^:]{0,20}:)", plain, re.I)
        for s in _SENT.split(raw):
            s = s.strip()
            if s:
                out.append((s, heading_verdict or bool(lead), item_no, intro or prev_plain))
        prev_plain = plain
    return out


YES_NO = re.compile(r"^\s*(?:is|are|was|were|does|do|did)\b", re.I)


def seeks_choice(question: str) -> bool:
    """True when the question asks the AI to pick or suggest something,
    including requests for ways or providers ("How can I ...", "Who can help
    ...", "Can I ... online?"). A yes/no question about one named thing
    ("Is X reliable?") does not, unless it compares ("Is X or Y better?")."""
    q = question or ""
    if COMPARISON_Q.search(q):
        return True
    if YES_NO.match(q):
        return False
    if re.search(r"\b(?:best|recommend|which|vs\.?|versus|cheapest|top|alternatives?|should i|where can i|"
                 r"who can|how (?:can|do|should) (?:i|we|you|a|an|my|our)|can i|what are (?:some |the )?(?:good|best|great)|"
                 r"what(?:'s| is) a good)\b", q, re.I):
        return True
    if re.search(r"^\s*(?:what|who|where)\b.*\b(?:most|least)\s+\w+", q, re.I):
        return True
    return bool(SEEKING.search(q)) and not INFO_ONLY.search(q)


def _near(match_spans: list[tuple[int, int]], cue: tuple[int, int], brand: list[tuple[int, int]],
          others: list[tuple[int, int]], window: int = 70) -> bool:
    """The cue belongs to this brand: a mention of it lies within ``window``
    characters and no other brand's mention is closer."""
    def dist(a: tuple[int, int]) -> int:
        return 0 if a[0] <= cue[1] and cue[0] <= a[1] else min(abs(a[0] - cue[1]), abs(cue[0] - a[1]))
    mine = min((dist(b) for b in brand), default=10**6)
    theirs = min((dist(o) for o in others), default=10**6)
    return mine <= window and mine <= theirs


def _directive_for(low: str, brand: list[tuple[int, int]], others: list[tuple[int, int]],
                   pronoun_ok: bool = False) -> re.Match[str] | None:
    """A directive cue aimed at this brand: the brand follows a verb cue
    within four words ("choose **X**"), or sits next to a noun cue ("X is my
    top pick", "Verdict: X")."""
    for d in DIRECTIVE.finditer(low):
        # "2. X: I recommend it" - in a list item headed by the brand (and no
        # other brand in the sentence) a pronoun after the cue means the brand.
        if pronoun_ok and not others and re.match(r"\s+(?:it|them|this one)\b", low[d.end():], re.I):
            return d
        for a, _ in brand:
            gap = low[d.end():a]
            if 0 <= a - d.end() <= 45 and len(gap.split()) <= 4 and not re.search(r"\b\w+ing\b|[.;]", gap):
                return d
        if re.search(r"(?:pick|choice|bet|option|recommendation|verdict|winner|go-to|stands? out|overall|value|"
                     r"worth \w+|port of call|all-rounder)$", d.group(0), re.I) and _near([], d.span(), brand, others, 50):
            return d
    return None


def _sentence_class(s: str, spans: list[tuple[int, int]], verdict: bool, seeking: bool = False,
                    heads_item: bool = False, others: list[tuple[int, int]] | None = None) -> tuple[str, str]:
    others = others or []
    plain = re.sub(r"[*_`]+", "", s)
    # positions of the brand in the plain sentence (markup removed)
    low = plain
    brand_pos = [m for m in spans]
    neg_direct = NEG_DIRECT.search(low)
    negative = None
    favourable = False
    for a, b in brand_pos:
        before, after = low[max(0, a - 60):a], low[b:b + 80]
        if re.search(FAVOURABLE + r"[^.;]{0,25}\bthan\s*$", before, re.I) or re.search(r"\b(?:instead of|rather than|over)\s*$", before, re.I) \
                or (re.search(r"\bunlike\s*$", before, re.I) and re.search(FAVOURABLE, low, re.I)):
            # "Unlike MySQL, SQLite runs in-process" states a difference;
            # it ranks the other option below only with a favourable word.
            negative = "another option is ranked above it"
        elif re.search(r"^[^.;]{0,40}\b(?:is|are|'s)?\s*" + FAVOURABLE + r"\s+than\b", after, re.I):
            favourable = True
        elif NEG_ABOUT.search(after[:70]) and not re.search(r"\b(?:no|without|few)\s+(?:\w+\s+)?$", after[:30]):
            negative = "drawback stated about it"
        elif re.search(r"\b(?:avoid|skip|steer clear of|not recommend|don't recommend|wouldn't recommend)\s+[^.;]{0,10}$", before, re.I):
            negative = "advised against"
    if negative:
        return "negative_comparison", negative
    if neg_direct and not DIRECTIVE.search(low[:neg_direct.start()]):
        return "negative_comparison", "advised against"
    d = _directive_for(low, spans, others, pronoun_ok=heads_item)
    suit = next((m for m in SUITABILITY.finditer(low) if _near([], m.span(), spans, others)), None)
    if not d and suit and (seeking or verdict):
        return "conditional", f"'{suit.group(0).strip()}'"
    if not d and seeking and spans and FOR_LEAD.match(low[:spans[0][0]]):
        return "conditional", "named as the answer for a stated need ('For ..., X')"
    if not d and seeking:
        p = next((m for m in PRAISE.finditer(low) if _near([], m.span(), spans, others)), None)
        if p or heads_item:
            why = f"put forward as a choice ('{p.group(0)}')" if p else "listed as an option in answer to a request for one"
            return ("conditional" if CONDITION.search(low) else "recommended"), why
    if favourable and not d and not verdict:
        return "descriptive", "compared favourably, with no advice to choose it"
    if d or verdict:
        why = f"'{d.group(0)}'" if d else "named under a verdict heading"
        if CONDITION.search(low):
            return "conditional", why + " with a condition"
        return "recommended", why
    return "descriptive", "named or described without advice to choose it"


def _to_plain(s: str, pairs: list[tuple[int, int]]) -> list[tuple[int, int]]:
    """Map spans in ``s`` to spans in ``s`` with markdown emphasis removed."""
    out = []
    for a, b in pairs:
        pre = re.sub(r"[*_`]+", "", s[:a])
        name = re.sub(r"[*_`]+", "", s[a:b])
        out.append((len(pre), len(pre) + len(name)))
    return out


def classify(body: str, brand_spans: list[tuple[int, int]], question: str = "",
             other_spans: list[tuple[int, int]] | None = None) -> Classification:
    """``brand_spans`` are character spans of accepted mentions in ``body``;
    ``other_spans`` those of the other tracked brands; ``question`` is the
    prompt the answer replies to."""
    units = _units(body)
    seeking = seeks_choice(question)
    comparison = bool(COMPARISON_Q.search(question or ""))
    other_spans = other_spans or []
    found: list[SentenceClass] = []
    cursor = 0
    for s, verdict, item_no, intro in units:
        start = body.find(s, cursor)
        if start < 0:
            start = body.find(s)
        if start >= 0:
            cursor = start + len(s)
        local = [(a - start, b - start) for a, b in brand_spans if start >= 0 and start <= a < start + len(s)]
        if not local:
            continue
        plain_local = _to_plain(s, local)
        plain_other = _to_plain(s, [(a - start, b - start) for a, b in other_spans if start <= a < start + len(s)])
        plain_s = re.sub(r"[*_`]+", "", s)
        item_text = re.sub(r"^\s*(?:\d{1,2}[.)]|[-*•])\s+", "", plain_s)
        # The brand heads an option: a list item, a heading or a paragraph
        # that opens with the bold name ("**Access Now** - ...").
        bold_lead = bool(re.match(r"^\s*(?:\d{1,2}[.)]\s*)?(?:\*\*|__|#+\s)", s))
        lead = (len(plain_s) - len(item_text)) + 3 if item_no > 0 else len(re.match(r"^[\s#\d.)]*", plain_s).group(0)) + 3
        heads = (item_no != 0 or bold_lead) and not comparison and any(a <= lead for a, _ in plain_local)
        cls, why = _sentence_class(s, plain_local, verdict, seeking, heads, plain_other)
        if cls == "descriptive" and item_no == 1 and RANKED_INTRO.search(intro or ""):
            cls, why = ("conditional" if CONDITION.search(s) else "recommended"), "first item of a ranked list"
        found.append(SentenceClass(s, cls, why))
    if not found:
        return Classification("descriptive", [])
    # recommended beats conditional, which beats a negative comparison,
    # which beats a plain description.
    best = min(found, key=lambda x: _RANK[x.cls])
    return Classification(best.cls, sorted(found, key=lambda x: _RANK[x.cls]))

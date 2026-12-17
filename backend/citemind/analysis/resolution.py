"""Entity resolution: decide which brand a name in an AI answer refers to.

A brand is written in many ways ("The Open University", "Open University",
"OU", "open.ac.uk") and many of those ways also name other things: "OU" is
also Ohio University, "EFF" is also a South African party, "Patagonia" is a
region, "Wise" is an ordinary word and "NHS" is part of "NHS England".

The resolver turns each brand into a set of *forms*, each with a strength:

* ``strong`` - the full name, an alias of several words, or the domain
  ("eff.org"). These are accepted wherever they appear, unless they are part
  of a longer proper name ("Open University of Catalonia").
* ``weak`` - acronyms, names written in lower case ("curl"), names of three
  letters or fewer, and a one-word name at the start of a sentence, where a
  capital letter proves nothing ("Wise choices ..."). These need support in
  the same answer: the brand's strong form, its domain, or a word
  from its own context (category, offerings, competitors) in the answer or
  the question. They are rejected when the answer spells out the acronym as
  something else ("Ohio University (OU)"), names an organisation the user
  excluded, or uses the word as a place ("hiking in Patagonia").

Every decision is recorded, so a rejected match can be shown and checked.
Nothing here calls a model.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from ..agents.text import STOPWORDS, content_tokens

FUNCTION_WORDS = {"the", "of", "a", "an", "and", "for", "de", "la", "le", "&"}
LEGAL_SUFFIX = re.compile(r"[\s,]+(?:ltd|limited|inc|llc|llp|plc|pvt|gmbh|co|corp|corporation|s\.?a\.?)\.?$", re.I)
# Words before a one-word name that make it a place ("in Patagonia").
LOCATIVE = {"in", "across", "visit", "visiting", "southern", "northern", "explore", "exploring", "trek", "trekking",
            "hiking", "travel", "travelling", "traveling", "region"}
# Words after a one-word brand that still name the same brand ("Revolut Business").
SAME_ENTITY_NEXT = {"business", "bank", "banking", "card", "cards", "app", "apps", "pro", "plus", "premium", "account",
                    "accounts", "platform", "group", "uk", "us", "usa", "inc", "ltd", "limited", "plc", "co", "online",
                    "website", "site", "store", "shop", "shops", "cafe", "café", "cafes", "foundation", "api", "cli",
                    "team", "support", "money", "pay", "transfer", "transfers"}
# Capitalised words that can sit before a brand without forming a new name.
OPENERS = {"the", "a", "an", "use", "try", "choose", "consider", "pick", "go", "with", "via", "and", "or", "but",
           "both", "like", "also", "while", "whereas", "unlike", "for", "if", "is", "are", "yes", "no", "verdict",
           "recommendation", "option", "winner", "best", "top", "alternatively", "however", "then",
           "uk", "us", "british", "official"}
# "Starling Bank" is also written "Starling", "Harvard University" "Harvard".
GENERIC_TAIL = re.compile(r"^((?:[A-Z][\w'&.-]*\s?){1,2})\s+(?:Bank|University|College|Coffee|Foundation|Company|"
                          r"Group|Inc|Corporation|Software|Labs?|Technologies|Systems|Restaurants?|Cafe|Café|Kitchen|"
                          r"Clinic|Hospital|Institute|Society|Trust)$")
_APOS = str.maketrans({"\u2019": "'", "\u2018": "'", "\u00a0": " "})


def normalise_text(text: str) -> str:
    return (text or "").translate(_APOS)


@dataclass
class EntitySpec:
    """A brand to look for. ``context`` words help confirm weak forms;
    ``exclude`` names other organisations whose presence rules weak forms out."""

    id: int
    name: str
    aliases: list[str] = field(default_factory=list)
    domain: str | None = None
    context: list[str] = field(default_factory=list)
    exclude: list[str] = field(default_factory=list)
    products: list[str] = field(default_factory=list)
    # Set when the user says the name is also an ordinary word or another
    # organisation's name: every one-word occurrence then needs support.
    ambiguous: bool = False


@dataclass
class Form:
    text: str
    strength: str  # strong | weak
    kind: str  # name | alias | acronym | short | domain
    pattern: re.Pattern[str]


@dataclass
class Occurrence:
    start: int
    end: int
    form: str
    kind: str
    strength: str
    accepted: bool
    reason: str


@dataclass
class Resolution:
    entity_id: int
    accepted: list[Occurrence]
    rejected: list[Occurrence]

    @property
    def matched(self) -> bool:
        return bool(self.accepted)

    @property
    def confidence(self) -> str:
        if any(o.strength == "strong" for o in self.accepted):
            return "high"
        return "medium" if self.accepted else "none"

    def summary(self) -> dict[str, Any]:
        return {"confidence": self.confidence,
                "forms": sorted({o.form for o in self.accepted}),
                "accepted": [{"form": o.form, "kind": o.kind, "reason": o.reason} for o in self.accepted[:5]],
                "rejected": [{"form": o.form, "kind": o.kind, "reason": o.reason, "at": o.start} for o in self.rejected[:8]]}


# --------------------------------------------------------------------------- forms
def _word_regex(word: str, first: bool) -> str:
    """A word written in lower case may also be capitalised ("NHS Website");
    a capitalised word may not be lowered ("the conversation" is not "The
    Conversation"), except function words ("the", "of")."""
    if word[:1].isalpha() and (word[0].islower() or (word.lower() in FUNCTION_WORDS)) and not (first and word[0].islower()):
        return "[" + word[0].upper() + word[0].lower() + "]" + re.escape(word[1:])
    return re.escape(word)


def _pattern(term: str, *, any_case: bool = False) -> re.Pattern[str]:
    """Whole-word pattern. Words are matched as written, except function
    words ("the", "of") whose first letter may change case; the all-capitals
    form also matches. Possessive "'s" is allowed after the name."""
    words = term.split()
    core = r"\s+".join(_word_regex(w, i == 0) for i, w in enumerate(words))
    alts = [core]
    upper = term.upper()
    if upper != term:
        alts.append(r"\s+".join(re.escape(w) for w in upper.split()))
    body = "|".join(f"(?:{a})" for a in alts)
    flags = re.I if any_case else 0
    return re.compile(r"(?<![\w@./-])(?:" + body + r")(?='s\b|[^\w-]|$)", flags)


def acronym(name: str) -> str | None:
    words = [w for w in re.split(r"[\s-]+", LEGAL_SUFFIX.sub("", name)) if w]
    sig = [w for w in words if w.lower() not in FUNCTION_WORDS]
    if len(sig) < 3 or not all(w[0].isalpha() for w in sig):
        return None
    return "".join(w[0].upper() for w in sig)


def _is_acronym(s: str) -> bool:
    return bool(re.fullmatch(r"[A-Z][A-Z0-9&]{1,5}", s))


def build_forms(spec: EntitySpec) -> list[Form]:
    name_words = spec.name.split()

    def alias_kind(a: str) -> str:
        # An alias made of the name's first words ("Costa" for "Costa
        # Coffee") is a short form and gets the short-form checks.
        w = a.split()
        return "short" if len(w) < len(name_words) and name_words[:len(w)] == w else "alias"

    raw: list[tuple[str, str]] = [(spec.name, "name")] + [(a, alias_kind(a)) for a in spec.aliases]
    base = LEGAL_SUFFIX.sub("", spec.name).strip(" ,.")
    if base and base != spec.name:
        raw.append((base, "short"))
    no_the = re.sub(r"^the\s+", "", base, flags=re.I)
    if no_the != base and len(no_the.split()) >= 2:
        raw.append((no_the, "short"))
    m = GENERIC_TAIL.match(base)
    if m and len(m.group(1)) > 3:
        raw.append((m.group(1).strip(), "short"))
    acr = acronym(spec.name)
    if acr:
        raw.append((acr, "acronym"))
    label = (spec.domain or "").split(".")[0].lower()
    forms: list[Form] = []
    seen: set[str] = set()
    for text, kind in raw:
        text = " ".join(str(text or "").split()).strip()
        if len(text) < 2 or text in seen:
            continue
        # A bare domain label ("monzo", "wise") is not a way people write the
        # brand; the domain itself is handled below.
        if kind == "alias" and text == label and text.lower() != spec.name.lower():
            continue
        seen.add(text)
        if "." in text and " " not in text:
            forms.append(Form(text, "strong", "domain", _pattern(text, any_case=True)))
            continue
        words = text.split()
        if _is_acronym(text):
            kind = "acronym" if kind != "name" else kind
            strength = "weak"
        elif len(words) >= 2 and not all(w.lower() in STOPWORDS | FUNCTION_WORDS for w in words[1:]):
            strength = "strong"
        elif len(words) == 1 and len(text) > 3 and text[0].isupper() and not spec.ambiguous:
            # A capitalised one-word name is a proper noun in mid-sentence;
            # at the start of a sentence it is judged per occurrence.
            strength = "positional"
        else:
            strength = "weak"
        # A long name ("London Review of Books") is distinctive in any case;
        # a short one ("The Conversation", "Open University") is not.
        long_name = strength == "strong" and sum(w.lower() not in FUNCTION_WORDS for w in words) >= 3
        forms.append(Form(text, strength, kind, _pattern(text, any_case=long_name)))
    # Tools are often written in lower case ("wget" for "Wget"). The lower-case
    # form is only taken where the answer marks it as a name or a command, in
    # code or bold ("`wget ...`", "**wget**") or before a command-line option,
    # so the ordinary word "wise" is not read as Wise.
    if len(name_words) == 1 and len(spec.name) > 3 and spec.name[0].isupper() and spec.name[1:].islower() \
            and spec.name.lower() not in {f.text for f in forms}:
        low = re.escape(spec.name.lower())
        forms.append(Form(spec.name.lower(), "weak", "lowercase", re.compile(
            r"(?:(?<=`)" + low + r"(?=[`\s])|(?<=\*\*)" + low + r"(?=\*\*)|(?<![\w@./-])" + low + r"(?=\s+--?[A-Za-z]))")))
    if spec.domain:
        d = spec.domain.lower().removeprefix("www.")
        if d not in {f.text.lower() for f in forms}:
            forms.append(Form(d, "strong", "domain", _pattern(d, any_case=True)))
    # Longest first, so "Pret A Manger" wins over "Pret".
    return sorted(forms, key=lambda f: len(f.text), reverse=True)


# --------------------------------------------------------------------------- checks
_CAP_WORD = re.compile(r"([A-Z][\w'&-]*)\s+$")
_NEXT_CAP = re.compile(r"^\s+([A-Z][\w&-]*)")
_OF_CAP = re.compile(r"^\s+of\s+(?:the\s+)?[A-Z]")
_LINE_START = re.compile(r"(^|[\n.!?:;]\s*|[*#>\-•]\s*|\d[.)]\s*)$")


def _at_sentence_start(text: str, start: int) -> bool:
    """True when nothing but markup, a list marker or sentence punctuation
    comes before ``start`` on its line."""
    head = re.sub(r"[*_`#>\s\[\(\"']+$", "", text[max(0, start - 80):start])
    if not head or head.endswith("\n"):
        return True
    line = head.split("\n")[-1]
    return bool(re.search(r"[.!?:;]$", line)) or bool(re.fullmatch(r"\s*(?:\d{1,2}[.)]|[-*•])?", line))


def _prev_word(text: str, start: int) -> str:
    m = re.search(r"([\w'-]+)[^\w\n]{0,2}$", text[max(0, start - 40):start])
    return m.group(1) if m else ""


def _part_of_longer_name(text: str, occ_start: int, occ_end: int, form: Form, strength: str,
                         own_words: set[str]) -> str | None:
    after = text[occ_end:occ_end + 40]
    if _OF_CAP.match(after) and " of " not in form.text:
        return "part of a longer name (\u2026 of \u2026)"
    before = text[max(0, occ_start - 40):occ_start]
    m = _CAP_WORD.search(before)
    if m:
        word = m.group(1)
        sentence_start = _at_sentence_start(before, m.start())
        if not sentence_start and word.lower().rstrip("'s") not in OPENERS and not word.endswith("'s") \
                and word.lower() not in own_words:
            return f"part of a longer name ('{word} {form.text}')"
    if (form.strength == "weak" or form.kind == "short") and len(form.text.split()) == 1:
        n = _NEXT_CAP.match(after)
        if n and n.group(1).lower() not in own_words and n.group(1).lower() not in OPENERS \
                and n.group(1).lower() not in SAME_ENTITY_NEXT and not after[:n.start(1)].count("\n"):
            return f"part of a longer name ('{form.text} {n.group(1)}')"
    return None


def _spelled_out_as_other(text: str, form: Form, spec: EntitySpec, names: list[str]) -> bool:
    """True when the answer expands this acronym as some other name, e.g.
    'Ohio University (OU)' or 'OU (Ohio University)'."""
    if form.kind not in ("acronym",) and not _is_acronym(form.text):
        return False
    a = re.escape(form.text)
    mine = {n.lower() for n in names}
    for m in re.finditer(r"((?:[A-Z][\w'&-]*\s+){1,6})\(\s*" + a + r"\s*\)", text):
        exp = m.group(1).strip().lower()
        if not any(exp.endswith(n) or n.endswith(exp) for n in mine):
            return True
    for m in re.finditer(r"(?<![\w-])" + a + r"\s*\(\s*((?:[A-Z][\w'&-]*\s*){1,6})\)", text):
        exp = m.group(1).strip().lower()
        if not any(exp.startswith(n) or n.startswith(exp) for n in mine):
            return True
    return False


def context_terms(spec: EntitySpec) -> set[str]:
    terms: set[str] = set()
    for t in spec.context + spec.products:
        terms.update(content_tokens(t))
    if spec.domain:
        terms.add(spec.domain.lower().removeprefix("www."))
    return {t for t in terms if len(t) > 3}


def resolve(text: str, spec: EntitySpec, *, question: str = "", forms: list[Form] | None = None,
            taken: list[tuple[int, int]] | None = None) -> Resolution:
    """Find and judge every occurrence of ``spec`` in ``text``. ``taken`` holds
    character spans already claimed by a longer brand name, which are skipped."""
    body = normalise_text(text)
    forms = forms or build_forms(spec)
    names = [spec.name] + [a for a in spec.aliases if not _is_acronym(a)]
    own_words = {w.lower() for n in [spec.name, *spec.aliases, *spec.products] for w in n.split()}
    accepted: list[Occurrence] = []
    rejected: list[Occurrence] = []
    covered: list[tuple[int, int]] = list(taken or [])
    for f in forms:
        for m in f.pattern.finditer(body):
            s, e = m.start(), m.end()
            if any(a <= s < b or a < e <= b for a, b in covered):
                continue
            covered.append((s, e))
            strength = f.strength
            if strength == "positional":
                strength = "weak" if _at_sentence_start(body, s) else "strong"
            if f.kind == "domain" and re.search(r"//(?:www\.)?$", body[max(0, s - 8):s]):
                continue  # part of a URL: a citation, not a mention
            reason = _part_of_longer_name(body, s, e, f, strength, own_words) if f.kind != "domain" else None
            if reason is None and len(f.text.split()) == 1 and f.kind not in ("acronym", "domain"):
                prev = _prev_word(body, s).lower()
                if prev in LOCATIVE and not body[e:e + 2] == "'s":
                    reason = f"used as a place ('{prev} {f.text}')"
            occ = Occurrence(s, e, f.text, f.kind, strength, reason is None, reason or "")
            (accepted if reason is None else rejected).append(occ)
    if not accepted:
        return Resolution(spec.id, [], rejected)
    if any(o.strength == "strong" for o in accepted):
        for o in accepted:
            o.reason = o.reason or ("full name or domain" if o.strength == "strong" else "full name also in answer")
        return Resolution(spec.id, sorted(accepted, key=lambda o: o.start), rejected)
    # Only weak forms were found: they need support.
    low = body.lower()
    excluded = [x for x in spec.exclude if x and x.lower() in low]
    keep: list[Occurrence] = []
    ctx = context_terms(spec)
    blob = set(content_tokens(body + " " + question)) | {w for w in ctx if w in (body + " " + question).lower()}
    support = sorted(ctx & blob)
    for o in accepted:
        f = next(x for x in forms if x.text == o.form)
        if excluded:
            o.accepted, o.reason = False, f"answer names {excluded[0]}, a different organisation"
        elif _spelled_out_as_other(body, f, spec, names):
            o.accepted, o.reason = False, "answer spells out the acronym as a different name"
        elif not ctx and not spec.ambiguous:
            # Nothing is known about the brand to check against (no domain,
            # category or products): accept, at medium confidence.
            o.reason = "short form; nothing known about this brand to check it against"
        elif not support:
            o.accepted, o.reason = False, "short or ambiguous form with nothing in the answer tying it to this brand"
        else:
            o.reason = "short form, supported by: " + ", ".join(support[:3])
        (keep if o.accepted else rejected).append(o)
    return Resolution(spec.id, sorted(keep, key=lambda o: o.start), rejected)


def resolve_all(text: str, specs: list[EntitySpec], *, question: str = "") -> dict[int, Resolution]:
    """Resolve several brands at once. Longer names claim their characters
    first, so "Costa Coffee" is not also counted as a mention of "Costa"."""
    pairs = [(spec, f) for spec in specs for f in build_forms(spec)]
    order = sorted(pairs, key=lambda p: len(p[1].text), reverse=True)
    body = normalise_text(text)
    claimed: dict[int, list[tuple[int, int]]] = {s.id: [] for s in specs}
    spans: list[tuple[int, int, int]] = []
    for spec, f in order:
        for m in f.pattern.finditer(body):
            if not any(a <= m.start() < b or a < m.end() <= b for a, b, sid in spans if sid != spec.id):
                spans.append((m.start(), m.end(), spec.id))
    for spec in specs:
        claimed[spec.id] = [(a, b) for a, b, sid in spans if sid != spec.id and
                            not any(a2 <= a and b <= b2 for a2, b2, s2 in spans if s2 == spec.id)]
    return {spec.id: resolve(text, spec, question=question, taken=claimed[spec.id]) for spec in specs}

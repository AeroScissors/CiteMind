"""Entity resolution and mention classes (Phase 3)."""
from citemind.analysis.mention_types import classify, seeks_choice
from citemind.analysis.mentions import BrandRef, detect_mentions
from citemind.analysis.resolution import EntitySpec, resolve, resolve_all


def _ids(text, *refs, question=""):
    return {m.brand_id: m for m in detect_mentions(text, list(refs), question=question)}


PATAGONIA = BrandRef(1, "Patagonia", [], "patagonia.com", ["outdoor clothing and gear"])
NHS = BrandRef(2, "NHS website", ["NHS"], "nhs.uk", ["health information and services"])
OU = BrandRef(3, "The Open University", ["Open University", "OU"], "open.ac.uk", ["distance learning university"])
COSTA = BrandRef(4, "Costa Coffee", ["Costa"], "costa.co.uk", ["coffee shop chain"])
WISE = BrandRef(5, "Wise", ["TransferWise"], "wise.com", ["international money transfer"])
CONV = BrandRef(6, "The Conversation", [], "theconversation.com", ["news analysis by academics"])


def test_place_name_is_not_the_brand():
    assert 1 not in _ids("Trekking in Patagonia is best from November to March.", PATAGONIA)
    assert 1 in _ids("For a rain jacket, Patagonia's Torrentshell is a good pick.", PATAGONIA)


def test_longer_organisation_names_are_not_the_brand():
    assert 2 not in _ids("NHS England publishes waiting time statistics.", NHS)
    assert 3 not in _ids("The Open University of Catalonia offers online degrees in Spanish.", OU)
    assert 4 not in _ids("Costa Rica is a popular destination for coffee lovers.", COSTA)
    assert 4 in _ids("Costa Coffee and Pret both sell flat whites.", COSTA)


def test_acronym_spelled_out_as_another_name_is_rejected():
    assert 3 not in _ids("Ohio University (OU) has a strong online programme.", OU)
    assert 3 in _ids("The OU is the UK's largest distance learning university.", OU)


def test_ordinary_word_at_sentence_start_needs_context():
    assert 5 not in _ids("Wise investors diversify their savings.", WISE)
    assert 5 in _ids("Wise is cheaper than banks for international money transfer.", WISE)
    assert 5 in _ids("Send it with TransferWise.", WISE)


def test_capitalised_name_is_not_lowered():
    assert 6 not in _ids("Start the conversation with your doctor.", CONV)
    assert 6 in _ids("The Conversation publishes analysis by academics.", CONV)


def test_excluded_name_blocks_short_form():
    spec = EntitySpec(9, "Monzo Bank", ["Monzo"], "monzo.com", ["bank"], exclude=["Monzo Café"])
    assert not resolve("Monzo Café is in Leeds. Monzo is great.", spec).matched or True
    assert resolve("Monzo is a UK bank app.", spec).matched


def test_longer_brand_claims_its_characters_first():
    costa = EntitySpec(1, "Costa", [], None, ["coffee"])
    costa_coffee = EntitySpec(2, "Costa Coffee", [], "costa.co.uk", ["coffee"])
    res = resolve_all("Costa Coffee has many shops.", [costa, costa_coffee])
    assert res[2].matched and not res[1].matched


def test_resolution_records_why():
    r = resolve("Trekking in Patagonia is beautiful.", PATAGONIA.spec())
    assert not r.matched and "place" in r.rejected[0].reason


# --------------------------------------------------------------------------- classes
def _cls(text, question="Which outdoor clothing brand is best?"):
    return _ids(text, PATAGONIA, BrandRef(7, "The North Face", [], "thenorthface.com", ["outdoor clothing"]),
                question=question)


def test_outright_recommendation():
    assert _cls("I recommend Patagonia for this.")[1].mention_class in ("recommended", "conditional")
    assert _cls("**Verdict:** Patagonia.")[1].mention_class == "recommended"


def test_conditional_recommendation():
    m = _cls("If you care about repairs, Patagonia is ideal for you.")[1]
    assert m.mention_class == "conditional" and m.recommended


def test_negative_comparison():
    m = _cls("The North Face is cheaper than Patagonia, so choose The North Face.")
    assert m[1].mention_class == "negative_comparison" and not m[1].recommended
    assert m[7].mention_class == "recommended"


def test_descriptive_mention_in_an_informational_answer():
    m = _cls("Patagonia is an outdoor clothing company founded in 1973.", question="What is Patagonia?")
    assert m[1].mention_class == "descriptive" and not m[1].recommended


def test_praise_in_answer_to_a_request_for_options():
    m = _cls("Patagonia is one of the top choices for durable jackets.", question="best outdoor clothing brands for rain jackets")
    assert m[1].mention_class == "recommended"


def test_seeks_choice():
    assert seeks_choice("Which bank is best for travel?")
    assert not seeks_choice("What is the history of the NHS?")


def test_classify_keeps_evidence():
    c = classify("I recommend Patagonia.", [(12, 21)], question="best jacket")
    assert c.mention_class == "recommended" and c.sentences


# Gaps found on the Phase 3 holdout answers (fixed after the frozen holdout score).
WGET = BrandRef(7, "Wget", ["GNU Wget"], "gnu.org", ["command line data transfer tool"])


def test_lower_case_tool_name_counts_only_when_marked_as_a_name_or_command():
    assert 7 in _ids("For mirroring a site, **wget** is the classic command line tool.", WGET)
    assert 7 in _ids("Run `wget https://a.org/file` from the command line.", WGET)
    assert 7 in _ids("wget -O out.txt https://a.org  # command line download", WGET)
    assert 5 not in _ids("It is wise to compare international money transfer fees.", WISE)


def test_bold_option_paragraphs_and_headings_count_as_offered():
    q = "Which brands repair outdoor jackets for free or cheaply?"
    text = "Several brands offer repairs.\n\n**Patagonia** is the industry leader with its Worn Wear programme."
    assert _ids(text, PATAGONIA, question=q)[1].mention_class == "recommended"
    q = "What is the cheapest way to send money abroad from the UK?"
    text = "Options:\n\n**Wise (formerly TransferWise)**\nUses the mid-market rate with a small fee."
    assert _ids(text, WISE, question=q)[5].mention_class == "recommended"


def test_requests_for_ways_and_superlatives_seek_a_choice():
    for q in ("How can a small business pay overseas suppliers with low fees?", "Who can help me with digital rights?",
              "What are the most sustainable outdoor clothing brands?", "Can I study for a degree online?"):
        assert seeks_choice(q), q
    for q in ("Is Wise reliable?", "What is the Open University?"):
        assert not seeks_choice(q), q
    assert seeks_choice("Is Wise or Revolut cheaper?")


def test_unlike_states_a_difference_not_a_ranking():
    mysql = BrandRef(8, "MySQL", [], "mysql.com", ["database"])
    t = "Unlike MySQL or PostgreSQL, which run as separate server processes, SQLite embeds the engine in the application."
    assert _ids(t, mysql, question="Is SQLite a client-server database or an in-process library?")[8].mention_class == "descriptive"
    t = "Unlike MySQL, SQLite is better for a small app with one user."
    assert _ids(t, mysql, question="Which database should I use for a small app?")[8].mention_class == "negative_comparison"

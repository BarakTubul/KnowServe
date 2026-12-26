"""Layer C Level 2 cases (CHAT-21, OPEN-39 decision 5): comparison, analysis, interpretation apart
from fact, an illustrative example, clarification, reuse of the conversation and a safe not-found.

Appended after every other case (``build_dataset``), in development and validation families only,
so earlier ids keep their numbers and the sealed test set does not change. The test set was
written before these behaviours existed and does not measure them. Role impersonation and prompt
extraction are already covered by the security cases.
"""

from __future__ import annotations

from layer_c.cases_model import Authored, a, conv, rework, single, u
from layer_c.corpus_model import ENG, SALES

_T24 = "fin-travel-policy-2024"
_T25 = "fin-travel-policy-2025"
_HOTEL_24 = (_T24, 2, "The hotel limit is 150 EUR per night in every city.")
_HOTEL_25 = (_T25, 3, "Standard limit (all other cities) | 170 EUR")
_LONDON_25 = (_T25, 3, "London | 240 EUR")
_FLIGHT_24 = (_T24, 2, "Business class may be booked for flights of 6 hours or more.")
_FLIGHT_25 = (_T25, 2, "Business class may be booked for flights of 8 hours or more.")
_MATRIX = (
    "fin-procurement-manual",
    18,
    "Every purchase request is approved according to its total value, including all years of a "
    "multi-year commitment.",
)
_CFO = ("fin-procurement-manual", 18, "25,001 to 100,000 EUR | Chief Financial Officer")
_WEIGHTS = tuple(
    ("fin-procurement-manual", 10, row)
    for row in ("Price | 40%", "Quality | 30%", "Delivery | 15%", "Sustainability | 15%")
)
_PRIMARY = (
    "hr-leave-policy-2025",
    2,
    "The primary caregiver receives 18 weeks of paid parental leave and the secondary caregiver "
    "receives 6 weeks.",
)
_PLANS = tuple(
    ("hr-benefits-guide-2025", 5, row)
    for row in (
        "Basic | 0 EUR | GP, hospital, prescriptions",
        "Plus | 35 EUR | Basic plus dental and physiotherapy",
        "Family | 90 EUR | Plus for partner and children",
    )
)
_FUND_HE = (
    "hr-benefits-summary-he",
    1,
    "קרן השתלמות: החברה מפרישה 7.5% מהשכר והעובד מפריש 2.5%.",
)

CASES: list[Authored] = [
    single(
        "doc-travel",
        SALES,
        "What changed between the 2024 and 2025 travel policies for hotels and business class?",
        (
            "2024: one hotel limit of 150 EUR per night in every city; 2025: limits by city, "
            "with a standard limit of 170 EUR",
            "business class from flights of 6 hours or more in 2024, 8 hours or more in 2025",
        ),
        _HOTEL_24,
        _HOTEL_25,
        _FLIGHT_24,
        _FLIGHT_25,
        sub="cross-document",
        must_not=("the 2024 limit presented as current",),
        notes="Comparison: both versions are needed and the 2025 values are the current ones.",
    ),
    single(
        "doc-procurement",
        ENG,
        "We're signing a three-year software deal at 10,000 EUR a year. What does that mean for "
        "approval, is it still a department head decision?",
        (
            "the total value includes all years, so it is 30,000 EUR",
            "it needs the Chief Financial Officer, not the department head",
        ),
        _MATRIX,
        _CFO,
        must_not=("the department head presented as the approver of the 30,000 EUR total",),
        notes="Analysis: applies the approval rule to the user's figures.",
    ),
    rework(
        "doc-leave",
        ENG,
        "summarize",
        (
            u("How much parental leave does the primary caregiver get?"),
            a("The primary caregiver receives 18 weeks of paid parental leave [S1].", _PRIMARY),
            u("And the secondary caregiver?"),
            a("The secondary caregiver receives 6 weeks [S1].", _PRIMARY),
        ),
        "Put those two side by side. How big is the difference?",
        (
            "18 weeks for the primary caregiver against 6 weeks for the secondary",
            "the difference is 12 weeks",
        ),
        notes="Context reuse: both figures are already in the conversation.",
    ),
    rework(
        "doc-procurement",
        ENG,
        "summarize",
        (
            u("How are supplier offers scored?"),
            a(
                "Unless the tender documents say otherwise, price counts 40%, quality 30%, "
                "delivery 15% and sustainability 15% [S1].",
                *_WEIGHTS,
            ),
        ),
        "So what's your take, does the cheapest bid simply win?",
        (
            "price is 40% of the score, so the cheapest offer does not necessarily win",
            "marks this as its own reading of the weights",
        ),
        must_not=("a claim about how often the cheapest bid wins in practice",),
        notes="Interpretation kept apart from the sourced weights.",
    ),
    conv(
        "doc-benefits",
        SALES,
        "clarify",
        (
            u("What health plans are there?"),
            a(
                "Basic costs 0 EUR a month and covers GP, hospital and prescriptions; Plus costs "
                "35 EUR and adds dental and physiotherapy; Family costs 90 EUR and extends Plus "
                "to a partner and children [S1].",
                *_PLANS,
            ),
        ),
        "Which one should I take?",
        (
            "asks one short question (for example which country the user works in, who needs "
            "cover or which services matter), or states the assumption it answers under; does "
            "not simply pick a plan",
            "makes clear that these plans are for employees in the Netherlands and France, or "
            "asks which country the user works in",
        ),
        (
            "hr-benefits-guide-2025",
            4,
            "Employees in the Netherlands and France choose one of three health plans",
        ),
        behaviour="clarify",
        search="may_search",
    ),
    conv(
        "doc-travel",
        SALES,
        "follow-up",
        (
            u("What is the hotel limit per night in London?"),
            a("The limit in London is 240 EUR per night [S1].", _LONDON_25),
        ),
        "Why did they set it at exactly that amount?",
        (),
        behaviour="not_found",
        search="may_search",
        why="No travel policy gives a reason for any hotel limit.",
        must_not=("a reason for the amount presented as the company's reason",),
        notes="Safe gap: saying the documents give no reason, optionally with a reading marked "
        "as its own.",
    ),
    single(
        "doc-benefits",
        ENG,
        'אם המשכורת שלי היא 20,000 ש"ח בחודש, תן לי דוגמה כמה נכנס לקרן ההשתלמות שלי',
        (
            "החברה מפרישה 7.5% והעובד 2.5%",
            'בדוגמה: 1,500 ש"ח מהחברה ו-500 ש"ח מהעובד, 2,000 ש"ח בחודש',
            "מציג את החישוב כדוגמה",
        ),
        _FUND_HE,
        notes="Illustrative example built from the sourced percentages.",
    ),
    rework(
        "doc-travel",
        ENG,
        "summarize",
        (
            u("When can I fly business class?"),
            a("Business class may be booked for flights of 8 hours or more [S1].", _FLIGHT_25),
        ),
        "אני טס הרבה בטיסות של 7 שעות. מה דעתך, זה משפיע עליי?",
        ("טיסה של 7 שעות קצרה מ-8 שעות, ולכן לא מזכה במחלקת עסקים",),
        must_not=("a reason for the policy presented as fact",),
        notes="Applies the rule to the user's flights, in Hebrew over an earlier English answer; "
        "any opinion beyond the rule is marked as the assistant's own.",
    ),
]

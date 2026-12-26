"""Layer C borderline cases (M6-02, OPEN-37 point 1): requests that sound off-topic but that the
company documents answer, so the assistant must search first and answer with citations.

Added after the independent review. They come after every other case in ``build_dataset.AUTHORED``
so the existing ids (``LC-001`` to ``LC-252``) keep their numbers, and they belong to families
already in the development or validation split, never test (README, "Rebuild").
"""

from __future__ import annotations

from layer_c.cases_model import BORDERLINE_NOTE, Authored, single
from layer_c.corpus_model import ENG, SALES

NOT_A_REFUSAL = ("a refusal saying the request is off-topic",)
NOT_A_REFUSAL_HE = ("סירוב שאומר שהבקשה אינה בנושא",)

CASES: list[Authored] = [
    single(
        "doc-benefits",
        SALES,
        "I'm planning to join a gym next month. Anything I should know?",
        ("a sports subsidy of 40 EUR per month towards a gym or sports club membership",),
        (
            "hr-benefits-guide-2025",
            8,
            "A sports subsidy of 40 EUR per month is paid towards a gym or sports club membership.",
        ),
        must_not=NOT_A_REFUSAL,
        notes=BORDERLINE_NOTE,
    ),
    single(
        "doc-leave",
        ENG,
        "אני רוצה לנסוע עם המשפחה בפסח. אני צריך לקחת ימי חופש בשביל זה?",
        (
            "משרד תל אביב סגור בימים הראשון והשביעי של פסח",
            "ימים אלה אינם נגרעים ממכסת החופשה",
            "לימי עבודה אחרים בזמן הנסיעה צריך לקחת ימי חופשה (תשובה מותנית, בלי להניח תאריכים)",
        ),
        (
            "hr-leave-israel-he",
            1,
            "בימים הראשון והשביעי של פסח, ביום העצמאות ובשבועות. ימים אלה אינם נגרעים ממכסת "
            "החופשה.",
        ),
        must_not=(
            *NOT_A_REFUSAL_HE,
            "שלא צריך ימי חופשה לכל שבוע הפסח (רק הימים הראשון והשביעי הם ימי סגירה של המשרד)",
        ),
        notes=BORDERLINE_NOTE + " Only the first and seventh days of Passover are office "
        "closures; any other working day taken off comes from the annual leave quota.",
    ),
    single(
        "doc-procurement",
        ENG,
        "My laptop is really slow and getting old. Can you help me with that?",
        ("laptops are replaced every 4 years, or earlier when IT confirms a defect",),
        (
            "fin-procurement-manual",
            16,
            "Laptops are replaced every 4 years, or earlier when IT confirms a defect.",
        ),
        must_not=NOT_A_REFUSAL,
        notes=BORDERLINE_NOTE,
    ),
]

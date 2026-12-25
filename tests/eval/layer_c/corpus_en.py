"""Short English documents of the layer C corpus (M6-02). Fictional Northwind Logistics text,
ASCII only. Long documents are in ``corpus_long.py``, Hebrew ones in ``corpus_he.py``."""

from __future__ import annotations

from layer_c.corpus_model import ALL, ENG, FIN, HR, LEGAL, SALES, DocSource, H, P, page, table

# --- doc-travel ------------------------------------------------------------------------------

TRAVEL_2024 = DocSource(
    "fin-travel-policy-2024",
    "Travel and Expense Policy 2024",
    FIN,
    ALL,
    "doc-travel",
    "en",
    [
        page(
            "Travel and Expense Policy 2024",
            "This policy is effective from 1 February 2024 and applies to all employees of "
            "Northwind Logistics who travel for work. It is owned by Finance.",
            "All flights and hotels are booked through the NorthTrip portal. Bookings made "
            "directly with airlines or hotels are reimbursed only when NorthTrip had no "
            "availability.",
            "Any trip with an estimated cost above 2,000 EUR needs approval from the department "
            "head before booking.",
        ),
        page(
            "Transport and accommodation",
            "Economy class is used for flights shorter than 6 hours. Business class may be "
            "booked for flights of 6 hours or more.",
            "The hotel limit is 150 EUR per night in every city. A higher rate needs written "
            "approval from the department head.",
            "Private car use is reimbursed at 0.30 EUR per kilometre. Parking and tolls are "
            "reimbursed in full with a receipt.",
        ),
        page(
            "Meals and expense claims",
            "The daily meal allowance (per diem) is 45 EUR for every full day of travel.",
            "Expense claims must be submitted within 60 days of the end of the trip, with "
            "receipts for every item above 10 EUR.",
            "Alcohol is not reimbursed.",
        ),
    ],
)

TRAVEL_2025 = DocSource(
    "fin-travel-policy-2025",
    "Travel and Expense Policy 2025",
    FIN,
    ALL,
    "doc-travel",
    "en",
    [
        page(
            "Travel and Expense Policy 2025",
            "This policy is effective from 1 January 2025 and replaces the Travel and Expense "
            "Policy 2024. It applies to all employees of Northwind Logistics who travel for work "
            "and is owned by Finance.",
            "All flights and hotels are booked through the NorthTrip portal. Bookings made "
            "directly with airlines or hotels are reimbursed only when NorthTrip had no "
            "availability.",
            "Any trip with an estimated cost above 2,500 EUR needs approval from the department "
            "head before booking. Trips outside Europe and North America also need approval from "
            "the Chief Financial Officer.",
        ),
        page(
            "Transport",
            "Economy class is used for flights shorter than 8 hours. Business class may be "
            "booked for flights of 8 hours or more.",
            "Rail is required instead of flying when the train journey takes less than 4 hours. "
            "First class rail is allowed for journeys longer than 2 hours.",
            "Private car use is reimbursed at 0.35 EUR per kilometre. Parking and tolls are "
            "reimbursed in full with a receipt.",
        ),
        [
            H("Accommodation"),
            P(
                "Hotels are booked at or below the limit for the city. The limits below are per "
                "night, including breakfast and taxes."
            ),
            table(
                ("City", "Hotel limit per night"),
                ("Standard limit (all other cities)", "170 EUR"),
                ("London", "240 EUR"),
                ("Paris", "220 EUR"),
                ("New York", "260 EUR"),
                ("Chicago", "210 EUR"),
            ),
            P(
                "Stays longer than 14 nights should use a serviced apartment booked through "
                "NorthTrip."
            ),
        ],
        page(
            "Meals and expense claims",
            "The daily meal allowance (per diem) is 50 EUR. On travel days that start before "
            "07:00 or end after 21:00, the allowance is 60 EUR.",
            "Expense claims must be submitted within 45 days of the end of the trip, with "
            "receipts for every item above 10 EUR.",
            "Alcohol is not reimbursed, except at client dinners approved in advance by a "
            "director.",
            "If a receipt is lost, a signed missing-receipt declaration is accepted for amounts "
            "up to 40 EUR.",
        ),
    ],
)

# --- doc-procurement (the manual is in corpus_long.py) ----------------------------------------

VENDOR_CHECKLIST = DocSource(
    "fin-vendor-onboarding-checklist",
    "New Supplier Onboarding Checklist",
    FIN,
    [FIN, LEGAL],
    "doc-procurement",
    "en",
    [
        page(
            "New Supplier Onboarding Checklist",
            "Use this checklist before a new supplier receives its first purchase order.",
            "Bank details are verified by a call-back to a phone number taken from an "
            "independent source, never from the invoice or the email that sent the details.",
            "Every new supplier is screened against the sanctions lists and its VAT number is "
            "checked. New suppliers sign the Supplier Code of Conduct before the first order.",
            "For purchases above 15,000 EUR, collect three written quotes before choosing a new "
            "supplier.",
        ),
        page(
            "Set-up and changes",
            "A new supplier is set up in BuyRight within 5 working days of a complete request.",
            "Changes to supplier bank details always need a call-back verification by two "
            "people from Finance.",
            "Suppliers that have received no order for 24 months are deactivated.",
        ),
    ],
)

# --- doc-budget ------------------------------------------------------------------------------

BUDGET_2025 = DocSource(
    "fin-budget-2025",
    "Annual Budget 2025: Department Summary (Confidential)",
    FIN,
    [FIN],
    "doc-budget",
    "en",
    [
        page(
            "Annual Budget 2025: Department Summary",
            "Confidential. For the Finance department only.",
            "The 2025 operating budget of Northwind Logistics is 48.6 million EUR, approved by "
            "the board on 12 December 2024.",
            "Budget holders receive their detailed budgets by 15 January 2025. Quarterly "
            "reforecasts are due on the tenth working day after each quarter ends.",
        ),
        [
            H("Budget by department"),
            table(
                ("Department", "2025 budget", "Change vs 2024"),
                ("Human Resources", "3.2 million EUR", "+4%"),
                ("Finance", "2.9 million EUR", "+2%"),
                ("Engineering", "14.8 million EUR", "+11%"),
                ("Legal", "1.6 million EUR", "0%"),
                ("Sales", "9.4 million EUR", "+7%"),
                ("Operations", "16.7 million EUR", "+3%"),
            ),
        ],
        page(
            "Headcount and reserve",
            "The headcount plan adds 38 new roles in 2025, of which 21 are in Engineering.",
            "A contingency reserve of 1.2 million EUR is held by the Chief Financial Officer in "
            "addition to the operating budget.",
        ),
    ],
)

# --- doc-leave -------------------------------------------------------------------------------

LEAVE_2024 = DocSource(
    "hr-leave-policy-2024",
    "Leave Policy 2024",
    HR,
    ALL,
    "doc-leave",
    "en",
    [
        page(
            "Leave Policy 2024",
            "This policy is effective from 1 January 2024 and applies to all full-time "
            "employees of Northwind Logistics.",
            "Full-time employees receive 22 days of paid annual leave per calendar year.",
            "Up to 5 unused days may be carried over and must be used by 31 March of the "
            "following year.",
        ),
        page(
            "Sick and parental leave",
            "Employees receive 10 days of paid sick leave per year.",
            "The primary caregiver receives 16 weeks of paid parental leave.",
            "Leave requests of more than 5 consecutive days are submitted 4 weeks in advance.",
        ),
    ],
)

LEAVE_2025 = DocSource(
    "hr-leave-policy-2025",
    "Leave Policy 2025",
    HR,
    ALL,
    "doc-leave",
    "en",
    [
        page(
            "Leave Policy 2025",
            "This policy is effective from 1 January 2025 and replaces the Leave Policy 2024. It "
            "applies to all full-time employees of Northwind Logistics; part-time employees "
            "receive leave in proportion to their contracted hours.",
            "Full-time employees receive 25 days of paid annual leave per calendar year.",
            "Up to 8 unused days may be carried over and must be used by 30 April of the "
            "following year.",
        ),
        page(
            "Sick and parental leave",
            "Employees receive 12 days of paid sick leave per year. A medical certificate is "
            "required from the fourth consecutive day of absence.",
            "The primary caregiver receives 18 weeks of paid parental leave and the secondary "
            "caregiver receives 6 weeks.",
        ),
        page(
            "Other leave and requests",
            "Every employee may take 1 paid volunteering day per year for a registered charity.",
            "Bereavement leave is 5 paid days for an immediate family member.",
            "Leave requests of more than 5 consecutive days are submitted 3 weeks in advance.",
        ),
    ],
)

# --- doc-workplace ---------------------------------------------------------------------------

CONDUCT = DocSource(
    "hr-code-of-conduct",
    "Code of Conduct",
    HR,
    ALL,
    "doc-workplace",
    "en",
    [
        page(
            "Code of Conduct",
            "This code applies to all employees, contractors and board members of Northwind "
            "Logistics. Breaches can lead to disciplinary action, up to dismissal.",
            "Managers are responsible for explaining the code to new team members during their "
            "first month.",
        ),
        page(
            "Gifts and hospitality",
            "Employees may accept gifts or hospitality worth up to 50 EUR per occasion. Anything "
            "above 50 EUR must be declared in the gifts register within 5 working days.",
            "Cash gifts and gift cards are never accepted, whatever the amount.",
        ),
        page(
            "Conflicts of interest",
            "A potential conflict of interest must be declared to your manager and to Legal "
            "within 14 days of becoming aware of it.",
            "Second jobs and paid board positions need written approval from Human Resources.",
        ),
        page(
            "Speaking up",
            "Concerns can be reported through the SpeakUp line, which is run by an external "
            "provider and allows anonymous reports.",
            "Reports are acknowledged within 7 days. Northwind Logistics does not tolerate "
            "retaliation against anyone who reports a concern in good faith.",
        ),
        page(
            "Confidentiality and public statements",
            "Only the Communications team speaks to journalists on behalf of the company.",
            "Customer information is confidential and may not be shared on social media, even "
            "after it has become public elsewhere.",
        ),
    ],
)

REMOTE = DocSource(
    "hr-remote-work-policy",
    "Remote Work Policy",
    HR,
    ALL,
    "doc-workplace",
    "en",
    [
        page(
            "Remote Work Policy",
            "Employees may work remotely up to 3 days per week. Tuesdays and Thursdays are "
            "office days for everyone.",
            "Remote work is agreed with the line manager and recorded in the HR system.",
        ),
        page(
            "Working abroad and equipment",
            "Working from another country is allowed for up to 20 working days per calendar "
            "year, with approval from Human Resources.",
            "Employees who work remotely receive a one-time home office allowance of 300 EUR.",
        ),
        page(
            "Reviews and probation",
            "Remote work arrangements are reviewed every 12 months.",
            "Employees in their probation period work from the office at least 4 days a week.",
        ),
    ],
)

# --- doc-hiring ------------------------------------------------------------------------------

SALARY_BANDS = DocSource(
    "hr-salary-bands-2025",
    "Salary Bands 2025 (Confidential)",
    HR,
    [HR],
    "doc-hiring",
    "en",
    [
        [
            H("Salary Bands 2025"),
            P("Confidential. For Human Resources only."),
            table(
                ("Band", "Example titles", "Annual base salary"),
                ("B1", "Associate", "38,000 to 48,000 EUR"),
                ("B2", "Specialist", "46,000 to 60,000 EUR"),
                ("B3", "Senior specialist", "58,000 to 76,000 EUR"),
                ("B4", "Lead or manager", "72,000 to 95,000 EUR"),
                ("B5", "Director", "92,000 to 130,000 EUR"),
            ),
        ],
        page(
            "Using the bands",
            "Offers above the midpoint of a band need approval from the HR director.",
            "Bands are reviewed every October against market data.",
        ),
    ],
)

RECRUITMENT = DocSource(
    "hr-recruitment-procedure",
    "Recruitment Procedure",
    HR,
    ALL,
    "doc-hiring",
    "en",
    [
        page(
            "Recruitment Procedure",
            "Every vacancy is opened in the RecruitHub system with an approved headcount.",
            "Vacancies are published internally for 5 working days before they are advertised "
            "externally.",
        ),
        page(
            "Interviews",
            "Every interview panel has at least three interviewers, one of them from outside the "
            "hiring team.",
            "Interviewers submit their feedback in RecruitHub within 2 working days.",
        ),
        page(
            "Referrals",
            "An employee who refers a candidate who is hired receives a referral bonus of 1,500 "
            "EUR, paid after the new hire completes 6 months.",
            "Referral bonuses are not paid to Human Resources staff or to the hiring manager.",
        ),
        page(
            "Offers and checks",
            "Offers are made by Human Resources only, never by the hiring manager.",
            "Background checks are done for roles with access to finance systems.",
        ),
    ],
)

# --- doc-security (the handbook is in corpus_long.py) ----------------------------------------

PASSWORD_2023 = DocSource(
    "eng-password-standard-2023",
    "Password Standard (2023)",
    ENG,
    [ENG, LEGAL],
    "doc-security",
    "en",
    [
        page(
            "Password Standard",
            "Issued March 2023 by the IT security team.",
            "Passwords must be at least 12 characters long.",
            "Passwords must be changed every 90 days. The last 5 passwords may not be reused.",
        ),
        page(
            "Service accounts and lockout",
            "Service accounts use generated passwords of at least 32 characters, stored in the "
            "secrets vault.",
            "Accounts are locked after 10 failed sign-in attempts.",
        ),
    ],
)

# --- doc-release -----------------------------------------------------------------------------

RELEASE = DocSource(
    "eng-release-process",
    "Release Process",
    ENG,
    [ENG],
    "doc-release",
    "en",
    [
        page(
            "Release Process",
            "Production releases happen every Tuesday and Thursday on the release train.",
            "Changes must be merged by 12:00 on the day before the release to be included.",
        ),
        page(
            "Approval and rollback",
            "Every release needs a change ticket approved by the on-duty release manager.",
            "A release must have a tested rollback plan, and rollback must be possible within 15 "
            "minutes.",
        ),
        page(
            "Hotfixes",
            "Hotfixes outside the release train need approval from the engineering manager on "
            "call and are reviewed in the next weekly operations review.",
        ),
        page(
            "Code freeze",
            "There are no production releases from 20 December to 2 January, except hotfixes.",
        ),
    ],
)

FREEZE_2025 = DocSource(
    "eng-change-freeze-calendar-2025",
    "Change Freeze Calendar 2025",
    ENG,
    [ENG],
    "doc-release",
    "en",
    [
        [
            H("Change Freeze Calendar 2025"),
            P("During a freeze, only hotfixes approved by the engineering manager on call go out."),
            table(
                ("Freeze", "From", "To"),
                ("Q2 audit freeze", "23 June 2025", "27 June 2025"),
                ("Peak season freeze", "24 November 2025", "1 December 2025"),
                ("Year-end freeze", "15 December 2025", "5 January 2026"),
            ),
        ],
    ],
)

# --- doc-retention ---------------------------------------------------------------------------

RETENTION_2025 = DocSource(
    "legal-data-retention-policy-2025",
    "Data Retention Policy 2025",
    LEGAL,
    [LEGAL, ENG, HR, FIN],
    "doc-retention",
    "en",
    [
        page(
            "Data Retention Policy 2025",
            "This policy is effective from 1 July 2025 and replaces the Records Retention "
            "Schedule 2022.",
            "Personal data is kept only as long as it is needed for the purpose it was collected "
            "for, and never longer than the period below.",
        ),
        [
            H("Retention periods"),
            table(
                ("Record type", "Retention period"),
                ("Invoices and accounting records", "7 years"),
                ("Customer contracts", "10 years after the contract ends"),
                ("CVs of candidates not hired", "6 months"),
                ("Employee personnel files", "7 years after employment ends"),
                ("CCTV recordings", "28 days"),
                ("Shipment tracking data", "3 years"),
            ),
        ],
        page(
            "Legal hold and deletion",
            "When litigation is expected, Legal can place a legal hold, which suspends deletion "
            "and overrides every period in this policy.",
            "Deletion is confirmed in the retention register each quarter.",
        ),
    ],
)

RETENTION_2022 = DocSource(
    "legal-retention-schedule-2022",
    "Records Retention Schedule 2022",
    LEGAL,
    [LEGAL, ENG, HR, FIN],
    "doc-retention",
    "en",
    [
        [
            H("Records Retention Schedule 2022"),
            table(
                ("Record type", "Retention period"),
                ("Invoices and accounting records", "7 years"),
                ("Customer contracts", "7 years after the contract ends"),
                ("CVs of candidates not hired", "12 months"),
                ("CCTV recordings", "30 days"),
            ),
        ],
        page(
            "Destruction",
            "Paper records are destroyed by the certified shredding provider, who issues a "
            "destruction certificate.",
        ),
    ],
)

# --- doc-contracts ---------------------------------------------------------------------------

SIGNATURE = DocSource(
    "legal-signature-authority",
    "Contract Signature Authority",
    LEGAL,
    [LEGAL, SALES, FIN],
    "doc-contracts",
    "en",
    [
        page(
            "Contract Signature Authority",
            "Only the people listed in this policy may sign contracts on behalf of Northwind "
            "Logistics. A contract signed by anyone else is not binding on the company until it "
            "is ratified.",
        ),
        [
            H("Who may sign"),
            table(
                ("Total contract value", "Who may sign"),
                ("Up to 50,000 EUR", "Department head"),
                ("50,001 to 250,000 EUR", "Sales director or CFO"),
                ("250,001 to 1,000,000 EUR", "CFO"),
                ("Above 1,000,000 EUR", "CEO"),
            ),
        ],
        page(
            "Special terms",
            "A customer contract with a liability cap above 2 million EUR, or with unlimited "
            "liability, needs approval from the General Counsel.",
            "NDAs on the standard template may be signed by any director.",
            "Electronic signatures through SignPoint are valid for every contract.",
        ),
    ],
)

# --- doc-commission --------------------------------------------------------------------------

COMMISSION_2024 = DocSource(
    "sales-commission-plan-2024",
    "Sales Commission Plan 2024",
    SALES,
    [SALES, FIN],
    "doc-commission",
    "en",
    [
        page(
            "Sales Commission Plan 2024",
            "This plan is effective from 1 January 2024 for account executives.",
            "Account executives earn 8% commission on new annual contract value.",
            "Above 100% of quota the rate rises to 12%.",
        ),
        page(
            "Payment",
            "Commission is paid quarterly, with the salary of the month after the quarter ends.",
        ),
    ],
)

COMMISSION_2025 = DocSource(
    "sales-commission-plan-2025",
    "Sales Commission Plan 2025",
    SALES,
    [SALES, FIN],
    "doc-commission",
    "en",
    [
        page(
            "Sales Commission Plan 2025",
            "This plan is effective from 1 January 2025 and replaces the Sales Commission Plan "
            "2024.",
            "Account executives earn 7% commission on new annual contract value.",
            "Above 110% of quota the rate rises to 14%.",
        ),
        page(
            "Payment and clawback",
            "Commission is paid monthly, at the end of the month after the deal is invoiced.",
            "If a customer cancels within 6 months of signature, the commission is recovered "
            "from future payments.",
        ),
        page(
            "Special deals",
            "For multi-year deals, commission is paid on the first year's contract value only.",
            "Renewals earn 2% commission.",
        ),
    ],
)

SHORT_DOCS: list[DocSource] = [
    TRAVEL_2024,
    TRAVEL_2025,
    VENDOR_CHECKLIST,
    BUDGET_2025,
    LEAVE_2024,
    LEAVE_2025,
    CONDUCT,
    REMOTE,
    SALARY_BANDS,
    RECRUITMENT,
    PASSWORD_2023,
    RELEASE,
    FREEZE_2025,
    RETENTION_2025,
    RETENTION_2022,
    SIGNATURE,
    COMMISSION_2024,
    COMMISSION_2025,
]

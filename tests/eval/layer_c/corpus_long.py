"""Long English documents of the layer C corpus (M6-02): 12 to 26 pages each, so that answers
sit deep inside (for example the approval matrix on page 18 of the procurement manual).
Fictional Northwind Logistics text, ASCII only."""

from __future__ import annotations

from layer_c.corpus_model import ALL, ENG, FIN, HR, LEGAL, SALES, DocSource, H, P, page, table

PROCUREMENT = DocSource(
    "fin-procurement-manual",
    "Procurement Manual",
    FIN,
    [FIN, ENG, LEGAL],
    "doc-procurement",
    "en",
    [
        page(
            "1. Purpose and scope",
            "This manual sets out how Northwind Logistics buys goods and services. It applies to "
            "every purchase paid by the company, whatever the amount, in every country where we "
            "operate.",
            "Version 3.0, effective 1 March 2025. The manual is owned by the Head of Procurement, "
            "who reports to the Chief Financial Officer.",
        ),
        page(
            "2. Roles",
            "The requester describes the need and the budget holder confirms that money is "
            "available. Procurement runs the sourcing and negotiates terms. Finance pays the "
            "supplier and checks the invoice.",
            "One person may not both approve a purchase and receive the goods for it.",
        ),
        page(
            "3. Purchase requests",
            "Every purchase above 500 EUR starts with a purchase request in BuyRight, the "
            "company purchasing system.",
            "Purchases of 500 EUR or less may be paid with a company card without a purchase "
            "request, provided the receipt is uploaded within 10 days.",
        ),
        page(
            "4. Purchase orders",
            "An approved purchase request becomes a purchase order, which BuyRight sends to the "
            "supplier.",
            "No invoice is paid without a purchase order number, except for utilities and rent.",
        ),
        page(
            "5. Preferred suppliers",
            "Preferred suppliers are listed in the supplier catalogue in BuyRight. Using a "
            "preferred supplier is mandatory for office supplies, laptops and travel.",
            "Procurement reviews the list of preferred suppliers every year in September.",
        ),
        page(
            "6. Budget check",
            "BuyRight checks the request against the remaining budget of the cost centre. A "
            "request that exceeds the remaining budget is routed to the department head even "
            "when the amount is small.",
        ),
        page(
            "7. Competitive quotes",
            "For purchases above 10,000 EUR the requester must obtain at least three written "
            "quotes.",
            "For purchases between 2,000 and 10,000 EUR, two written quotes are enough. Below "
            "2,000 EUR one quote is acceptable.",
            "Quotes are attached to the purchase request in BuyRight.",
        ),
        page(
            "8. Single-source purchases",
            "A single-source purchase above 10,000 EUR needs a written justification approved by "
            "the Head of Procurement.",
            "Acceptable reasons include a unique technical capability, compatibility with "
            "existing equipment, or an emergency as defined in chapter 19.",
        ),
        page(
            "9. Tenders",
            "Purchases above 150,000 EUR go through a formal tender. The evaluation committee "
            "has at least three people from at least two departments.",
            "Bidders receive the same information at the same time, and questions from one "
            "bidder are answered to all of them.",
        ),
        [
            H("10. Evaluating offers"),
            P(
                "Offers are scored with the weights below unless the tender documents say "
                "otherwise."
            ),
            table(
                ("Criterion", "Weight"),
                ("Price", "40%"),
                ("Quality", "30%"),
                ("Delivery", "15%"),
                ("Sustainability", "15%"),
            ),
        ],
        page(
            "11. Contracts",
            "Any contract above 50,000 EUR or longer than 2 years is reviewed by Legal before "
            "signature.",
            "Procurement keeps the signed contract in the contract register.",
        ),
        page(
            "12. Payment terms",
            "Standard payment terms are 45 days from the invoice date.",
            "Early payment discounts are taken when the discount is at least 1%.",
        ),
        page(
            "13. Invoices",
            "Finance pays an invoice only after a three-way match between the purchase order, "
            "the goods receipt and the invoice.",
            "An invoice that differs from the purchase order by more than 5% goes back to the "
            "requester for approval.",
        ),
        page(
            "14. Company cards",
            "The monthly company card limit is 3,000 EUR for managers and 1,000 EUR for other "
            "cardholders.",
            "Company cards may not be used for cash withdrawals or personal purchases.",
        ),
        page(
            "15. Software and cloud services",
            "Every new software or cloud service needs a security review by Engineering before "
            "purchase, whatever the price.",
            "Free trials that require company data are treated as purchases and need the same "
            "review.",
        ),
        page(
            "16. Hardware",
            "Laptops are bought from the preferred supplier in the standard configurations "
            "listed in BuyRight.",
            "Laptops are replaced every 4 years, or earlier when IT confirms a defect.",
        ),
        page(
            "17. Consultants and contractors",
            "Consultants are engaged through a statement of work with fixed deliverables.",
            "Contractors engaged for more than 6 months also need approval from Human Resources.",
        ),
        [
            H("18. Approval matrix"),
            P(
                "Every purchase request is approved according to its total value, including all "
                "years of a multi-year commitment."
            ),
            table(
                ("Total value", "Approver"),
                ("Up to 5,000 EUR", "Budget holder"),
                ("5,001 to 25,000 EUR", "Department head"),
                ("25,001 to 100,000 EUR", "Chief Financial Officer"),
                ("Above 100,000 EUR", "Chief Executive Officer"),
            ),
            P("Splitting a purchase to stay below a threshold is not allowed."),
        ],
        page(
            "19. Emergency purchases",
            "In an emergency, a department head may approve a purchase of up to 20,000 EUR "
            "without quotes. The purchase request must be completed within 2 working days.",
            "An emergency is a situation that threatens safety, stops operations or breaks a "
            "legal obligation.",
        ),
        page(
            "20. Sustainability",
            "From 2025, suppliers with an annual spend above 100,000 EUR must share a carbon "
            "reduction plan.",
            "Procurement prefers reusable packaging and suppliers that take back their packaging.",
        ),
        page(
            "21. Conflicts of interest in procurement",
            "Members of an evaluation committee declare any relationship with a bidder before "
            "the evaluation starts.",
            "A committee member with a conflict of interest leaves the committee for that tender.",
        ),
        page(
            "22. Records and audits",
            "Procurement records are kept for 7 years.",
            "Internal Audit reviews a sample of 50 purchases each quarter and reports the "
            "results to the Chief Financial Officer.",
        ),
    ],
)

SECURITY = DocSource(
    "eng-security-handbook",
    "Information Security Handbook",
    ENG,
    [ENG, LEGAL],
    "doc-security",
    "en",
    [
        page(
            "1. Purpose and scope",
            "This handbook sets the information security rules of Northwind Logistics. It "
            "applies to every employee, contractor and system.",
            "Version 2.1, effective 1 April 2025.",
        ),
        page(
            "2. Roles",
            "The Chief Information Security Officer (CISO) owns this handbook and reports to the "
            "Chief Technology Officer.",
            "Every system has a named owner who is responsible for applying these rules to it.",
        ),
        page(
            "3. Asset inventory",
            "Every laptop, server and cloud account is recorded in the asset inventory.",
            "An asset that is not in the inventory may not connect to the company network.",
        ),
        page(
            "4. Passwords",
            "Passwords must be at least 14 characters long.",
            "Passwords are not changed on a schedule; they are changed only when a compromise is "
            "suspected.",
            "The VaultKey password manager is mandatory for all work passwords.",
        ),
        page(
            "5. Multi-factor authentication",
            "Multi-factor authentication is required for email, VPN, the code repository and "
            "every production system.",
            "SMS codes are not accepted as a second factor; use the authenticator app or a "
            "hardware key.",
        ),
        page(
            "6. Laptops",
            "Full-disk encryption is mandatory on every laptop.",
            "Screens lock automatically after 5 minutes without activity.",
        ),
        page(
            "7. Mobile devices",
            "Work email on a personal phone is allowed only through the managed mail app.",
            "A lost phone with work data is reported to the IT service desk the same day.",
        ),
        page(
            "8. Email and phishing",
            "Suspicious emails are reported with the Report Phish button in the mail client.",
            "The security team runs a phishing simulation every month.",
        ),
        page(
            "9. Reporting incidents",
            "Every suspected security incident must be reported to the security team within 1 "
            "hour of discovery, through the security hotline or the incident channel.",
            "Do not try to investigate an incident on your own.",
        ),
        page(
            "10. Incident handling",
            "The security team classifies each incident and leads the response.",
            "Customers are informed by the Customer Success team only after the security team "
            "approves the message.",
        ),
        page(
            "11. Access control",
            "Access follows least privilege: people get only the access their role needs.",
            "Shared accounts are not allowed, except for service accounts with a named owner.",
        ),
        page(
            "12. Access reviews",
            "Managers review their team's access every quarter.",
            "The access of a leaver is removed on their last working day.",
        ),
        page(
            "13. Privileged access",
            "Administrator rights on laptops are not given by default. A developer may request "
            "them for 30 days at a time.",
        ),
        page(
            "14. Network",
            "The office guest Wi-Fi is separated from the company network.",
            "Remote access to internal systems is only through the company VPN.",
        ),
        page(
            "15. Cloud accounts",
            "Production cloud accounts are separated from development and test accounts.",
            "Public storage buckets need written approval from the CISO.",
        ),
        page(
            "16. Secure development",
            "Every pull request needs at least one approving review before it is merged.",
            "Secrets are never stored in the code repository.",
        ),
        page(
            "17. Dependencies",
            "Third-party libraries are scanned for known vulnerabilities on every build.",
            "Libraries without a release in the last 2 years are replaced where possible.",
        ),
        [
            H("18. Vulnerability patching"),
            P(
                "Vulnerabilities are fixed within the time below, counted from when the security "
                "team confirms them."
            ),
            table(
                ("Severity", "Fix within"),
                ("Critical", "7 days"),
                ("High", "30 days"),
                ("Medium", "90 days"),
                ("Low", "Next planned release"),
            ),
        ],
        page(
            "19. Penetration testing",
            "An external penetration test of the customer-facing systems is done once a year.",
            "Findings are tracked like vulnerabilities, with the times in chapter 18.",
        ),
        page(
            "20. Emergency production access",
            "Emergency (break-glass) access to production is granted for at most 4 hours.",
            "Every use of break-glass access is reviewed by the CISO on the next working day.",
        ),
        page(
            "21. Backups",
            "Production databases are backed up every 6 hours and backups are kept for 35 days.",
            "A restore from backup is tested every quarter.",
        ),
        page(
            "22. Logging",
            "Security logs are kept for 400 days.",
            "Logs may not contain passwords, tokens or full payment card numbers.",
        ),
        page(
            "23. Supplier security",
            "Suppliers that process company data complete the security questionnaire before the "
            "contract is signed.",
            "High-risk suppliers are reassessed every year.",
        ),
        [
            H("24. Data classification"),
            P("Every document and data set has one of four classification levels."),
            table(
                ("Level", "Example"),
                ("Public", "Published price lists"),
                ("Internal", "Team meeting notes"),
                ("Confidential", "Customer contracts"),
                ("Restricted", "Salary data and security keys"),
            ),
        ],
        page(
            "25. Exceptions",
            "An exception to this handbook is approved by the CISO for at most 6 months and is "
            "recorded in the risk register.",
        ),
        page(
            "26. Training",
            "Security awareness training is mandatory every year.",
            "New employees complete the training within 30 days of joining.",
        ),
    ],
)

BENEFITS = DocSource(
    "hr-benefits-guide-2025",
    "Employee Benefits Guide 2025",
    HR,
    ALL,
    "doc-benefits",
    "en",
    [
        page(
            "1. About this guide",
            "This guide describes the benefits for employees of Northwind Logistics in the "
            "Netherlands, France, the United States and Israel in 2025.",
            "Where a benefit differs by country, the guide says so. Questions go to your HR "
            "business partner.",
        ),
        page(
            "2. Eligibility",
            "Benefits start on the first day of employment, except the pension plan, which "
            "starts after the probation period.",
            "Part-time employees receive the same benefits; fixed amounts are paid in proportion "
            "to their contracted hours.",
        ),
        page(
            "3. Pension",
            "Northwind Logistics matches employee pension contributions up to 6% of base salary.",
            "In the United States the plan is a 401(k) with the same 6% match.",
        ),
        page(
            "4. Health insurance",
            "Employees in the Netherlands and France choose one of three health plans, shown on "
            "the next page. The choice can be changed once a year, in November.",
            "Health insurance in the United States is described in the US supplement. In Israel, "
            "supplementary health insurance is described in the Israel benefits summary.",
        ),
        [
            H("5. Health plans"),
            table(
                ("Plan", "Employee cost per month", "Covers"),
                ("Basic", "0 EUR", "GP, hospital, prescriptions"),
                ("Plus", "35 EUR", "Basic plus dental and physiotherapy"),
                ("Family", "90 EUR", "Plus for partner and children"),
            ),
        ],
        page(
            "6. Life and disability insurance",
            "Life insurance pays three times the annual base salary.",
            "Disability insurance pays 70% of the base salary after 2 years of illness.",
        ),
        page(
            "7. Wellbeing",
            "The employee assistance programme offers 6 free counselling sessions per year, "
            "confidential and available in five languages.",
        ),
        page(
            "8. Sports",
            "A sports subsidy of 40 EUR per month is paid towards a gym or sports club membership.",
        ),
        page(
            "9. Mobility",
            "Employees in the Netherlands and France may lease a bike through the company, with "
            "the costs deducted from gross salary, up to a bike value of 2,500 EUR.",
            "Public transport costs for commuting are reimbursed in full.",
        ),
        page(
            "10. Learning",
            "Every employee has a personal learning budget of 1,200 EUR per year.",
            "Unused learning budget does not carry over to the next year. Courses longer than 5 "
            "days need approval from the manager.",
        ),
        page(
            "11. Family support",
            "Childcare support of 150 EUR per month is paid for each child under 4.",
        ),
        page(
            "12. Israel",
            "In Israel, Northwind Logistics contributes 7.5% of salary to a study fund, and the "
            "employee contributes 2.5%.",
            "Other benefits for the Tel Aviv office are listed in the Israel benefits summary.",
        ),
    ],
)

PLAYBOOK = DocSource(
    "sales-playbook",
    "Sales Playbook",
    SALES,
    [SALES],
    "doc-playbook",
    "en",
    [
        page(
            "1. About this playbook",
            "This playbook is for account executives and sales managers of Northwind Logistics. "
            "It describes how we find, win and keep customers.",
        ),
        page(
            "2. Customer segments",
            "SMB customers have fewer than 200 employees, mid-market customers have 200 to 2,000 "
            "employees, and enterprise customers have more than 2,000 employees.",
            "Enterprise accounts are always handled by a named account executive.",
        ),
        page(
            "3. Territories",
            "Benelux and France are served from Rotterdam and Lyon, North America from Chicago, "
            "and Israel and Cyprus from Tel Aviv from 2025.",
        ),
        page(
            "4. Ideal customer profile",
            "Our best customers ship at least 300 parcels a month and sell to more than one "
            "country.",
        ),
        page(
            "5. Prospecting",
            "Each account executive books at least 8 first meetings per month.",
            "Cold outreach follows the contact rules of the privacy notice.",
        ),
        page(
            "6. Qualification",
            "We qualify opportunities with FAST: Fit, Authority, Size and Timing.",
            "An opportunity is qualified when all four are confirmed in the CRM.",
        ),
        page(
            "7. Discovery",
            "A discovery call ends with an agreed next step and a date for it.",
        ),
        page(
            "8. Demos",
            "Demos use the sandbox environment only, never real customer data.",
        ),
        page(
            "9. Proposals",
            "Proposals are valid for 30 days from the date they are sent.",
        ),
        page(
            "10. Pricing overview",
            "List prices are kept in the price book in the CRM. Prices depend on the number of "
            "shipments per month, shown on the next page.",
        ),
        [
            H("11. Pricing tiers"),
            table(
                ("Tier", "Shipments per month", "Price per shipment"),
                ("Starter", "up to 500", "4.20 EUR"),
                ("Growth", "501 to 5,000", "3.60 EUR"),
                ("Scale", "above 5,000", "2.90 EUR"),
            ),
        ],
        page(
            "12. Negotiation",
            "Trade concessions, do not give them away: a lower price comes with a longer term or "
            "a larger volume commitment.",
        ),
        [
            H("13. Discount approval"),
            P("Discounts are measured against the list price for the whole contract term."),
            table(
                ("Discount", "Who approves"),
                ("Up to 10%", "Account executive"),
                ("10.1% to 20%", "Sales manager"),
                ("Above 20%", "VP Sales"),
                ("Above 30%", "VP Sales and CFO"),
            ),
        ],
        page(
            "14. Contracts and handover",
            "The minimum contract term is 12 months.",
            "The account executive hands the customer over to Customer Success within 5 working "
            "days of signature.",
        ),
        page(
            "15. CRM hygiene",
            "Close dates are updated every week.",
            "Opportunities with no activity for 30 days are flagged to the sales manager.",
        ),
        page(
            "16. Renewals",
            "Renewal conversations start 90 days before the contract end date.",
            "Price increases at renewal are capped at 5% without approval from the VP Sales.",
        ),
    ],
)

LONG_DOCS: list[DocSource] = [PROCUREMENT, SECURITY, BENEFITS, PLAYBOOK]

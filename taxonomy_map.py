"""
Canonical mapping from XBRL taxonomy concept names (Danish GAAP "fsa"
taxonomy from Erhvervsstyrelsen, and IFRS "ifrs-full" taxonomy) to a
single canonical set of income-statement / employee line items.

Matching is done on the *local name* of the XBRL element only (the
part after the ":"), ignoring namespace prefix and namespace URI
version, since:
  - the same concept keeps the same local name across taxonomy
    versions/years (only the schema URL/version changes), and
  - prefixes are assigned arbitrarily per filing (e.g. "e:", "fsa:",
    "c:" all refer to the same http://xbrl.dcca.dk/fsa namespace in
    different files).

Add new local names to CONCEPT_MAP as new variants are discovered in
additional filings; nothing else needs to change.
"""

# canonical_code -> tuple of known XBRL local element names that mean it
CANONICAL_CONCEPTS = {
    "revenue": ["Revenue", "RevenueAndOperatingIncome"],
    "other_operating_income": ["OtherOperatingIncome"],
    "raw_materials_consumables": ["RawMaterialsAndConsumablesUsed", "CostOfSales"],
    "other_external_expenses": ["OtherExternalExpenses", "OtherExpenseByNature"],
    "gross_result": ["GrossResult", "GrossProfit"],
    "staff_costs_total": ["EmployeeBenefitsExpense"],
    "wages_and_salaries": ["WagesAndSalaries"],
    "pension_costs": ["PostemploymentBenefitExpense"],
    "social_security_costs": ["SocialSecurityContributions"],
    "other_staff_costs": ["OtherEmployeeExpense"],
    "avg_employees": ["AverageNumberOfEmployees"],
    "depreciation_amortisation_impairment": [
        "DepreciationAmortisationExpenseAndImpairmentLossesOfPropertyPlantAndEquipmentAndIntangibleAssetsRecognisedInProfitOrLoss",
        "DepreciationAmortisationExpenseAndImpairmentLossesOfPropertyPlantAndEquipmentRecognisedInProfitOrLoss",
        "DepreciationAndAmortisationExpense",
        "DepreciationAmortisationAndImpairmentLossReversalOfImpairmentLossRecognisedInProfitOrLoss",
    ],
    "operating_profit": [
        "ProfitLossFromOrdinaryOperatingActivities",
        "ProfitLossFromOperatingActivities",
    ],
    "income_from_investments": ["IncomeFromInvestmentsInGroupEnterprises"],
    "finance_income": ["OtherFinanceIncome", "FinanceIncome"],
    "finance_expenses": ["OtherFinanceExpenses", "FinanceCosts"],
    "net_financials": ["ResultsFromNetFinancials", "FinanceIncomeCost"],
    "profit_before_tax": [
        "ProfitLossFromOrdinaryActivitiesBeforeTax",
        "ProfitLossBeforeTax",
    ],
    "tax_expense": [
        "TaxExpenseOnOrdinaryActivities",
        "TaxExpense",
        "IncomeTaxExpenseContinuingOperations",
    ],
    "profit_loss": ["ProfitLoss"],

    # --- Balance sheet: assets ---
    "total_assets": ["Assets"],
    "noncurrent_assets": ["NoncurrentAssets"],
    "current_assets": ["CurrentAssets"],
    "intangible_assets": [
        "IntangibleAssets",
        "IntangibleAssetsAndGoodwill",
        "IntangibleAssetsOtherThanGoodwill",
    ],
    "property_plant_equipment": [
        "PropertyPlantAndEquipment",
        "PropertyPlantAndEquipmentIncludingRightOfUseAssets",
        "PropertyPlantAndEquipmentAndRightOfUseAssets",
    ],
    "inventories": ["Inventories"],
    "trade_receivables": ["ShorttermTradeReceivables", "CurrentTradeReceivables"],
    "cash_and_cash_equivalents": ["CashAndCashEquivalents", "CashEquivalents"],

    # --- Balance sheet: equity & liabilities ---
    "total_equity": ["Equity"],
    "contributed_capital": ["ContributedCapital", "IssuedCapital"],
    "share_premium": ["SharePremium"],
    "retained_earnings": ["RetainedEarnings"],
    "provisions": ["Provisions"],
    "noncurrent_liabilities": ["LongtermLiabilitiesOtherThanProvisions", "NoncurrentLiabilities"],
    "current_liabilities": ["ShorttermLiabilitiesOtherThanProvisions", "CurrentLiabilities"],
    "total_liabilities": ["LiabilitiesOtherThanProvisions", "Liabilities"],
    "total_equity_and_liabilities": ["LiabilitiesAndEquity", "EquityAndLiabilities"],

    # --- Cash flow statement ---
    "cash_flow_operating": ["CashFlowsFromUsedInOperatingActivities"],
    "cash_flow_investing": ["CashFlowsFromUsedInInvestingActivities"],
    "cash_flow_financing": ["CashFlowsFromUsedInFinancingActivities"],
    "net_change_in_cash": ["IncreaseDecreaseInCashAndCashEquivalents"],
    "dividend_paid": ["DividendPaidCashFlow", "DividendPaid"],
    # Transfer-market/capex proxy: cash actually paid to acquire
    # intangible assets (which for a football club is dominated by
    # player registration/transfer fees) and property/plant/equipment,
    # as reported in the cash flow statement's investing activities
    # section. Present for all 12 clubs and (unlike AdditionsToIntangible
    # Assets, considered and rejected earlier) not broken down by asset
    # class via a dimension - a single whole-company figure.
    "capex_intangible_assets": ["PurchaseOfIntangibleAssetsClassifiedAsInvestingActivities"],
    "capex_property_plant_equipment": ["PurchaseOfPropertyPlantAndEquipmentClassifiedAsInvestingActivities"],
    # The other side of capex_intangible_assets: cash actually received in
    # the year from selling intangible assets (for a football club, mainly
    # transfer fees). Not the same as the booked transfer gain - instalments
    # not yet paid by the buying club are not included.
    "proceeds_intangible_assets": ["ProceedsFromSalesOfIntangibleAssetsClassifiedAsInvestingActivities"],
}

# Gross cost/expense line items are, by definition, a non-negative
# magnitude ("how much was spent on X") - but some filings tag them with
# a negative sign (a preparer/software convention difference, not a real
# accounting result). Confirmed as a genuine source-data inconsistency,
# not a parsing bug: e.g. Brøndby's own 2019 filing tags FinanceCosts as
# -4,148,000, while its 2020 filing tags the *same* prior-year fact as
# +4,148,000. These codes are normalised to abs(value) at extraction
# time so the same concept always has the same sign regardless of which
# filing/year/software it came from.
#
# Deliberately excluded: net/result figures (net_financials,
# profit_before_tax, profit_loss, tax_expense - tax_expense can be
# genuinely negative, i.e. a tax benefit), income figures (revenue,
# other_operating_income, income_from_investments - a genuine loss on
# investments is a real negative), and balance-sheet/cash-flow figures
# like total_equity or net_change_in_cash, which are meaningful and
# common to see negative (e.g. negative equity from accumulated losses).
ALWAYS_POSITIVE_CODES = {
    "raw_materials_consumables",
    "other_external_expenses",
    "staff_costs_total",
    "wages_and_salaries",
    "pension_costs",
    "social_security_costs",
    "other_staff_costs",
    "depreciation_amortisation_impairment",
    "finance_expenses",
    "capex_intangible_assets",
    "capex_property_plant_equipment",
}

# flat lookup: local_name -> canonical_code
CONCEPT_MAP = {}
for _code, _names in CANONICAL_CONCEPTS.items():
    for _name in _names:
        assert _name not in CONCEPT_MAP, (
            f"XBRL concept {_name!r} is listed under both "
            f"{CONCEPT_MAP[_name]!r} and {_code!r} in CANONICAL_CONCEPTS - "
            f"pick one canonical code for it."
        )
        CONCEPT_MAP[_name] = _code
del _code, _names, _name

# canonical_code -> (danish label, english label, unit type: 'monetary' | 'count', category)
# category is one of: 'income_statement', 'balance_sheet', 'cash_flow', 'employees'
CANONICAL_META = {
    "revenue": ("Nettoomsætning", "Revenue", "monetary", "income_statement"),
    "other_operating_income": ("Andre driftsindtægter", "Other operating income", "monetary", "income_statement"),
    "raw_materials_consumables": ("Vareforbrug", "Raw materials and consumables used", "monetary", "income_statement"),
    "other_external_expenses": ("Andre eksterne omkostninger", "Other external expenses", "monetary", "income_statement"),
    "gross_result": ("Bruttoresultat", "Gross result", "monetary", "income_statement"),
    "staff_costs_total": ("Personaleomkostninger i alt", "Total employee benefits expense", "monetary", "income_statement"),
    "wages_and_salaries": ("Løn og gager", "Wages and salaries", "monetary", "income_statement"),
    "pension_costs": ("Pensioner", "Post-employment (pension) benefit expense", "monetary", "income_statement"),
    "social_security_costs": ("Andre omkostninger til social sikring", "Social security contributions", "monetary", "income_statement"),
    "other_staff_costs": ("Andre personaleomkostninger", "Other employee expense", "monetary", "income_statement"),
    "avg_employees": ("Gennemsnitligt antal ansatte", "Average number of employees", "count", "employees"),
    "depreciation_amortisation_impairment": ("Af- og nedskrivninger", "Depreciation, amortisation and impairment losses", "monetary", "income_statement"),
    "operating_profit": ("Resultat af primær drift", "Operating profit/loss", "monetary", "income_statement"),
    "income_from_investments": ("Indtægter af kapitalandele", "Income from investments in group enterprises", "monetary", "income_statement"),
    "finance_income": ("Finansielle indtægter", "Finance income", "monetary", "income_statement"),
    "finance_expenses": ("Finansielle omkostninger", "Finance expenses", "monetary", "income_statement"),
    "net_financials": ("Finansielle poster, netto", "Net financials", "monetary", "income_statement"),
    "profit_before_tax": ("Resultat før skat", "Profit/loss before tax", "monetary", "income_statement"),
    "tax_expense": ("Skat af årets resultat", "Tax expense", "monetary", "income_statement"),
    "profit_loss": ("Årets resultat", "Profit/loss for the year", "monetary", "income_statement"),

    "total_assets": ("Aktiver i alt", "Total assets", "monetary", "balance_sheet"),
    "noncurrent_assets": ("Anlægsaktiver", "Non-current assets", "monetary", "balance_sheet"),
    "current_assets": ("Omsætningsaktiver", "Current assets", "monetary", "balance_sheet"),
    "intangible_assets": ("Immaterielle anlægsaktiver", "Intangible assets", "monetary", "balance_sheet"),
    "property_plant_equipment": ("Materielle anlægsaktiver", "Property, plant and equipment", "monetary", "balance_sheet"),
    "inventories": ("Varebeholdninger", "Inventories", "monetary", "balance_sheet"),
    "trade_receivables": ("Tilgodehavender fra salg", "Trade receivables", "monetary", "balance_sheet"),
    "cash_and_cash_equivalents": ("Likvide beholdninger", "Cash and cash equivalents", "monetary", "balance_sheet"),

    "total_equity": ("Egenkapital i alt", "Total equity", "monetary", "balance_sheet"),
    "contributed_capital": ("Virksomhedskapital", "Contributed/issued capital", "monetary", "balance_sheet"),
    "share_premium": ("Overkurs ved emission", "Share premium", "monetary", "balance_sheet"),
    "retained_earnings": ("Overført resultat", "Retained earnings", "monetary", "balance_sheet"),
    "provisions": ("Hensatte forpligtelser", "Provisions", "monetary", "balance_sheet"),
    "noncurrent_liabilities": ("Langfristede gældsforpligtelser", "Non-current liabilities", "monetary", "balance_sheet"),
    "current_liabilities": ("Kortfristede gældsforpligtelser", "Current liabilities", "monetary", "balance_sheet"),
    "total_liabilities": ("Gældsforpligtelser i alt", "Total liabilities", "monetary", "balance_sheet"),
    "total_equity_and_liabilities": ("Passiver i alt", "Total equity and liabilities", "monetary", "balance_sheet"),

    "cash_flow_operating": ("Pengestrøm fra driftsaktivitet", "Cash flow from operating activities", "monetary", "cash_flow"),
    "cash_flow_investing": ("Pengestrøm fra investeringsaktivitet", "Cash flow from investing activities", "monetary", "cash_flow"),
    "cash_flow_financing": ("Pengestrøm fra finansieringsaktivitet", "Cash flow from financing activities", "monetary", "cash_flow"),
    "net_change_in_cash": ("Årets forskydning i likvider", "Net increase/decrease in cash and cash equivalents", "monetary", "cash_flow"),
    "dividend_paid": ("Udbetalt udbytte", "Dividend paid", "monetary", "cash_flow"),
    "capex_intangible_assets": ("Køb af immaterielle anlægsaktiver", "Purchase of intangible assets (incl. player registrations)", "monetary", "cash_flow"),
    "capex_property_plant_equipment": ("Køb af materielle anlægsaktiver", "Purchase of property, plant and equipment", "monetary", "cash_flow"),
    "proceeds_intangible_assets": ("Salg af immaterielle anlægsaktiver", "Proceeds from sale of intangible assets (incl. player registrations)", "monetary", "cash_flow"),
}

# Order to emit columns/rows in, for readability of output.
CANONICAL_ORDER = list(CANONICAL_META.keys())

CLUB_DISPLAY_NAMES = {
    "AGF": "AGF",
    "achorsens": "AC Horsens",
    "FCK": "FC København",
    "FC_Nordsjælland": "FC Nordsjælland",
    "Midtjylland": "FC Midtjylland",
    "OB": "Odense Boldklub",
    "Randers": "Randers FC",
    "brøndby": "Brøndby IF",
    "lyngby": "Lyngby Boldklub",
    "silkeborg": "Silkeborg IF",
    "sønderjyske": "SønderjyskE",
    "viborg": "Viborg FF",
    "aab": "AaB",
    "aarhus_fremad": "Aarhus Fremad",
    "ab": "Akademisk Boldklub",
    "b93": "B.93",
    "esbjerg": "Esbjerg fB",
    "fc_roskilde": "FC Roskilde",
    "fredericia": "FC Fredericia",
    "hb_koge": "HB Køge",
    "hillerod": "Hillerød Fodbold",
    "hobro": "Hobro IK",
    "Hvidovre": "Hvidovre IF",
    "kolding": "Kolding IF",
    "middelfart": "Middelfart Boldklub",
    "naestved": "Næstved Boldklub",
    "nykobing": "Nykøbing FC",
    "skive_ik": "Skive IK",
    "thisted_fc": "Thisted FC",
    "vejle": "Vejle Boldklub",
    "vendsyssel": "Vendsyssel FF",
    "vsk_aarhus": "VSK Aarhus",
}

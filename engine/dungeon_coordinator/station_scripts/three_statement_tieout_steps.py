"""Offline deterministic steps of the Three-Statement Tie-Out level. One file, all its script rooms; no model.

Made 2026-11-29 from the tie-out rules of the 3-statement-model skill of NousResearch/hermes-agent (the skill's own
header: Apache-2.0, adapted from Anthropic's financial-services plugin suite; see CREDITS.md). That skill fills Excel
workbooks and has no code. This level builds no workbook: it takes a finished three-statement model as data and says,
rule by rule, which of the skill's checks hold in the figures given.

Owner (2026-11-29): "we want quotes that are accurate numbers that are right and failures known".
  numbers right     every rule is one script (one room, one rule) made of a general part plus its operands; where a
                    rule is an equation the room writes its signed terms and the engine's lock adds them up again
  quotes accurate   every line of the report is a line of the figures sheet pasted by id under the quote lock
  failures known    a rule that does not hold is a finding with its amount; a rule whose operands are missing is
                    "not checked", which is a known failure and never a pass; nothing is corrected, plugged or rounded away

GENERAL PARTS (nothing about a particular rule in them; the settings are the only difference between uses):
  two_figures_tie            left terms = right terms, each period            settings: left, right, scope
  parts_add_up               signed parts add up to a stated total            settings: parts, total, scope
  roll_forward               opening + additions - deductions = closing       settings: opening, additions, deductions, closing
  opening_is_prior_closing   this period's opening = last period's closing    settings: opening, closing
  figure_is_rate_times_base  figure = rate x base (optionally 1 + rate, or divided by a day count)
  at_most_share_of_base      figure <= share x base (base floored at zero)    settings: figure, share, base
  zero_unless                figure is zero unless a driver is negative / positive
  sign_of_figure             figures are not negative / not positive          settings: figures, sign, scope
  sign_follows_change        a flow has the opposite / same sign as the change in a balance
  ratio_in_range             numerator / denominator (x a factor) inside a stated low, high, with a warning band
  ordered_across_scenarios   upside > base > downside (or the reverse) for a figure or a ratio, each projected period
  labels_agree, label_stated a stated label is present / the same in every block
  plus the frame copied from the contractor-1099 and financial-analyst packs: label lines, piece store, slot k of n,
  read-back, collect, figures sheet, no figure without a source, paste by id, no digit outside a pasted line, quotes
  gate, receipt.
Private to this module: the layout of the starter file, the table RULES (which part with which operands), the
structure used to confirm a model's pick of a line, the wording of the lines.

Money is decimal throughout (python Decimal); no binary float touches a figure.
"""

from __future__ import annotations

import hashlib
import json
import re
from decimal import Decimal, InvalidOperation
from pathlib import Path

LINE_SLOTS = 4
EMPTY_SLOT = 'EMPTY-SLOT'
NO_LINE = '{"line": "no-such-line"}'
STATEMENTS = {'income_statement': 'income statement', 'balance_sheet': 'balance sheet', 'cash_flow': 'cash flow statement'}
SHORT = {'is': 'income_statement', 'bs': 'balance_sheet', 'cf': 'cash_flow'}

# The standard lines of each statement, in plain words (shown to a model when a line has no stated key).
CANON = {
    'income_statement': {
        'revenue': 'sales for the period', 'cogs': 'direct cost of the work sold', 'gross_profit': 'revenue less direct cost',
        'sales_marketing': 'selling and marketing cost', 'general_admin': 'office and administrative cost',
        'research_development': 'research, design development and prototyping cost', 'stock_comp': 'pay given in shares or options',
        'depreciation': 'depreciation and amortisation charge', 'total_operating_expenses': 'all operating expenses together',
        'ebit': 'operating profit before interest and tax', 'ebitda': 'operating profit before interest, tax and depreciation',
        'interest_expense': 'interest on loans', 'ebt': 'profit before income tax', 'tax_expense': 'income tax charge',
        'net_income': 'profit after tax'},
    'balance_sheet': {
        'cash': 'money in the bank', 'accounts_receivable': 'amounts customers still owe for work already billed',
        'inventory': 'materials and stock on hand', 'total_current_assets': 'all current assets together',
        'ppe_net': 'vehicles, tools, equipment and buildings after depreciation', 'deferred_tax_asset': 'future tax saving carried as an asset',
        'total_assets': 'all assets together', 'accounts_payable': 'amounts still owed to suppliers and subcontractors',
        'current_debt': 'loan principal due within a year', 'total_current_liabilities': 'all current liabilities together',
        'long_term_debt': 'loan principal due after a year', 'total_liabilities': 'all liabilities together',
        'common_stock_apic': 'money the owners paid in for their shares', 'retained_earnings': 'profits kept in the business since it began',
        'total_equity': 'all equity together'},
    'cash_flow': {
        'net_income': 'profit after tax, the starting line', 'depreciation': 'depreciation added back', 'stock_comp': 'share-based pay added back',
        'change_accounts_receivable': 'cash effect of the change in what customers owe', 'change_inventory': 'cash effect of the change in stock on hand',
        'change_accounts_payable': 'cash effect of the change in what is owed to suppliers', 'cash_from_operations': 'all operating cash flow together',
        'capex': 'cash spent on vehicles, tools and equipment', 'cash_from_investing': 'all investing cash flow together',
        'debt_issuance': 'cash received from new loans', 'debt_repayment': 'loan principal paid back',
        'equity_issuance': 'cash received from owners for new shares', 'dividends': 'cash paid out to the owners as dividends',
        'cash_from_financing': 'all financing cash flow together', 'net_change_in_cash': 'the change in cash for the period',
        'beginning_cash': 'cash at the start of the period', 'ending_cash': 'cash at the end of the period'},
}

# How the lines of a statement add up (private; used only to confirm a model's pick of a line).
STRUCTURE = {
    'income_statement': [('gross_profit', 'revenue -cogs'),
                         ('total_operating_expenses', 'sales_marketing general_admin research_development stock_comp depreciation'),
                         ('ebit', 'gross_profit -total_operating_expenses'), ('ebitda', 'ebit depreciation'), ('ebt', 'ebit -interest_expense'),
                         ('net_income', 'ebt -tax_expense')],
    'balance_sheet': [('total_current_assets', 'cash accounts_receivable inventory'), ('total_assets', 'total_current_assets ppe_net deferred_tax_asset'),
                      ('total_current_liabilities', 'accounts_payable current_debt'), ('total_liabilities', 'total_current_liabilities long_term_debt'),
                      ('total_equity', 'common_stock_apic retained_earnings'), ('total_assets', 'total_liabilities total_equity')],
    'cash_flow': [('cash_from_operations', 'net_income depreciation stock_comp change_accounts_receivable change_inventory change_accounts_payable'),
                  ('cash_from_investing', 'capex'), ('cash_from_financing', 'debt_issuance debt_repayment equity_issuance dividends'),
                  ('net_change_in_cash', 'cash_from_operations cash_from_investing cash_from_financing'), ('ending_cash', 'beginning_cash net_change_in_cash')],
}
# A second proof where a schedule carries the same figure: (sign, schedule path).
CROSS = {
    ('balance_sheet', 'accounts_receivable'): (1, 'working_capital.accounts_receivable.closing'),
    ('balance_sheet', 'inventory'): (1, 'working_capital.inventory.closing'),
    ('balance_sheet', 'accounts_payable'): (1, 'working_capital.accounts_payable.closing'),
    ('balance_sheet', 'ppe_net'): (1, 'fixed_assets.closing'), ('balance_sheet', 'retained_earnings'): (1, 'retained_earnings.closing'),
    ('balance_sheet', 'common_stock_apic'): (1, 'equity.closing'), ('cash_flow', 'dividends'): (-1, 'retained_earnings.dividends'),
    ('cash_flow', 'capex'): (-1, 'fixed_assets.capex'), ('cash_flow', 'depreciation'): (1, 'fixed_assets.depreciation'),
    ('income_statement', 'depreciation'): (1, 'fixed_assets.depreciation'), ('income_statement', 'interest_expense'): (1, 'debt.interest'),
}

# ---- the rules: which general part, with which operands ---------------------------------------------------------
# A term is [-]ref[@-1]; "a|b" takes b when the file has no a (named as a doubt); "?ref" counts as zero when absent;
# "ifre:ref" / "ifapic:ref" count only when the file says share-based pay is credited to retained earnings / paid-in capital.

CATEGORIES = [  # (code, line prefix, title in the report, where it is in the skill)
    ('cu', 'CU', 'Currency consistency', 'Check Categories, section 1'),
    ('bs', 'BS', 'Balance sheet integrity', 'Check Categories, section 2; Step 4 balance sheet; Step 5; Core Linkages'),
    ('cf', 'CF', 'Cash flow integrity', 'Check Categories, section 3; Step 4 cash flow; Step 5; Core Linkages'),
    ('ca', 'CA', 'Cash flow statement arithmetic', 'needed by section 3; added by this level'),
    ('re', 'RE', 'Retained earnings', 'Check Categories, section 4; Step 4; Step 5; Core Linkages'),
    ('wc', 'WC', 'Working capital', 'Check Categories, section 5; Step 4 supporting schedules'),
    ('db', 'DB', 'Debt schedule', 'Check Categories, section 6; Step 4'),
    ('eq', 'EQ', 'Equity financing', 'Check Categories, section 6b; Core Linkages'),
    ('nl', 'NL', 'Net operating loss schedule', 'Check Categories, section 6c'),
    ('sc', 'SC', 'Scenario hierarchy', 'Check Categories, section 7'),
    ('fi', 'FI', 'Formula integrity, as far as figures can show it', 'Check Categories, section 8; Step 4 income statement'),
    ('cv', 'CV', 'Credit metric thresholds', 'Check Categories, section 9'),
    ('is', 'IS', 'Income statement', 'Step 4, income statement quality checks'),
    ('fa', 'FA', 'Fixed asset schedule', 'Step 4, supporting schedule quality checks'),
    ('sg', 'SG', 'Sign conventions', 'Sign Convention Reference; Step 4'),
]
WCS = 'sch.working_capital.'
RULES = []


def rule(rule_id, part, title, **settings):
    RULES.append({'id': rule_id, 'category': rule_id.split('-', 1)[0], 'part': part, 'title': title, 'settings': settings})


rule('cu-currency-stated', 'label_stated', 'The currency is named in the assumptions', label='assumptions.currency')
rule('cu-currency-consistent', 'labels_agree', "Every statement and schedule states the file's currency", field='currency')
rule('cu-units-consistent', 'labels_agree', "Every statement and schedule states the file's units", field='units')

rule('bs-balance', 'two_figures_tie', 'Assets = liabilities + equity', left='bs.total_assets', right='bs.total_liabilities bs.total_equity')
rule('bs-current-assets-add-up', 'parts_add_up', 'Current assets add up to their total',
     parts='bs.cash bs.accounts_receivable bs.inventory', total='bs.total_current_assets')
rule('bs-assets-add-up', 'parts_add_up', 'Assets add up to total assets',
     parts='bs.total_current_assets bs.ppe_net bs.deferred_tax_asset', total='bs.total_assets')
rule('bs-current-liabilities-add-up', 'parts_add_up', 'Current liabilities add up to their total',
     parts='bs.accounts_payable bs.current_debt', total='bs.total_current_liabilities')
rule('bs-liabilities-add-up', 'parts_add_up', 'Liabilities add up to total liabilities',
     parts='bs.total_current_liabilities bs.long_term_debt', total='bs.total_liabilities')
rule('bs-equity-adds-up', 'parts_add_up', 'Equity adds up to total equity', parts='bs.common_stock_apic bs.retained_earnings', total='bs.total_equity')
rule('bs-assets-not-negative', 'sign_of_figure', 'No asset is negative', sign='not negative',
     figures='bs.cash bs.accounts_receivable bs.inventory bs.ppe_net bs.deferred_tax_asset bs.total_assets')
rule('bs-liabilities-not-negative', 'sign_of_figure', 'No liability is negative', sign='not negative',
     figures='bs.accounts_payable bs.current_debt bs.long_term_debt bs.total_liabilities')

rule('cf-cash-ties-to-balance-sheet', 'two_figures_tie', 'Ending cash on the cash flow statement = cash on the balance sheet',
     left='cf.ending_cash', right='bs.cash')
rule('cf-monthly-cash-ties-to-annual', 'two_figures_tie', 'Closing cash of the last month = closing cash of the year',
     left='mon.closing_cash', right='cf.ending_cash', scope='monthly')
rule('cf-net-income-ties', 'two_figures_tie', 'Net income on the cash flow statement = net income on the income statement',
     left='cf.net_income', right='is.net_income')
rule('cf-depreciation-ties-to-schedule', 'two_figures_tie', 'Depreciation added back = depreciation of the fixed asset schedule',
     left='cf.depreciation', right='sch.fixed_assets.depreciation')
rule('cf-income-statement-depreciation-ties', 'two_figures_tie', 'Depreciation on the income statement = depreciation of the fixed asset schedule',
     left='is.depreciation', right='sch.fixed_assets.depreciation')
rule('cf-stock-comp-ties', 'two_figures_tie', 'Share-based pay added back = share-based pay on the income statement',
     left='cf.stock_comp', right='is.stock_comp')
rule('cf-change-receivables-ties', 'two_figures_tie', 'Change in receivables on the cash flow statement = minus the change in the working capital schedule',
     left='cf.change_accounts_receivable', right='-%saccounts_receivable.closing %saccounts_receivable.opening' % (WCS, WCS))
rule('cf-change-inventory-ties', 'two_figures_tie', 'Change in inventory on the cash flow statement = minus the change in the working capital schedule',
     left='cf.change_inventory', right='-%sinventory.closing %sinventory.opening' % (WCS, WCS))
rule('cf-change-payables-ties', 'two_figures_tie', 'Change in payables on the cash flow statement = the change in the working capital schedule',
     left='cf.change_accounts_payable', right='%saccounts_payable.closing -%saccounts_payable.opening' % (WCS, WCS))
rule('cf-capex-ties-to-schedule', 'two_figures_tie', 'Capital spending on the cash flow statement = minus the additions of the fixed asset schedule',
     left='cf.capex', right='-sch.fixed_assets.capex')
rule('cf-debt-financing-ties', 'two_figures_tie', 'Loans drawn less loans repaid = the change in debt on the balance sheet',
     left='cf.debt_issuance cf.debt_repayment', right='bs.current_debt bs.long_term_debt -bs.current_debt@-1 -bs.long_term_debt@-1', scope='from_second')
rule('cf-beginning-cash-is-prior-ending', 'opening_is_prior_closing', 'Beginning cash = ending cash of the period before',
     opening='cf.beginning_cash', closing='cf.ending_cash')

rule('ca-operations-add-up', 'parts_add_up', 'The operating lines add up to cash from operations', total='cf.cash_from_operations',
     parts='cf.net_income cf.depreciation cf.stock_comp cf.change_accounts_receivable cf.change_inventory cf.change_accounts_payable')
rule('ca-investing-adds-up', 'parts_add_up', 'The investing lines add up to cash from investing', parts='cf.capex', total='cf.cash_from_investing')
rule('ca-financing-adds-up', 'parts_add_up', 'The financing lines add up to cash from financing', total='cf.cash_from_financing',
     parts='cf.debt_issuance cf.debt_repayment cf.equity_issuance cf.dividends')
rule('ca-net-change-adds-up', 'parts_add_up', 'Operations, investing and financing add up to the net change in cash',
     parts='cf.cash_from_operations cf.cash_from_investing cf.cash_from_financing', total='cf.net_change_in_cash')
rule('ca-ending-cash-rolls', 'roll_forward', 'Beginning cash + net change = ending cash',
     opening='cf.beginning_cash', additions='cf.net_change_in_cash', deductions='', closing='cf.ending_cash')

rule('re-roll-across-statements', 'two_figures_tie',
     'Prior retained earnings + net income + share-based pay where the file credits it there - dividends +/- adjustments = retained earnings',
     left='bs.retained_earnings@-1 is.net_income ifre:is.stock_comp cf.dividends ?sch.retained_earnings.adjustments', right='bs.retained_earnings',
     scope='from_second')
rule('re-schedule-rolls', 'roll_forward', 'The retained earnings schedule rolls forward',
     opening='sch.retained_earnings.opening', additions='sch.retained_earnings.net_income ?sch.retained_earnings.stock_comp ?sch.retained_earnings.adjustments',
     deductions='sch.retained_earnings.dividends', closing='sch.retained_earnings.closing')
rule('re-opening-is-prior-closing', 'opening_is_prior_closing', 'Retained earnings schedule: opening = closing of the period before',
     opening='sch.retained_earnings.opening', closing='sch.retained_earnings.closing')
rule('re-schedule-ties-to-balance-sheet', 'two_figures_tie', 'Retained earnings schedule closing = retained earnings on the balance sheet',
     left='sch.retained_earnings.closing', right='bs.retained_earnings')

for _key, _name, _base, _days in (('accounts_receivable', 'receivables', 'is.revenue', 'dso'), ('inventory', 'inventory', 'is.cogs', 'dio'),
                                  ('accounts_payable', 'payables', 'is.cogs', 'dpo')):
    rule('wc-%s-ties' % _name, 'two_figures_tie', 'Working capital schedule %s = %s on the balance sheet' % (_name, _name),
         left='%s%s.closing' % (WCS, _key), right='bs.' + _key)
    rule('wc-%s-opening-is-prior-closing' % _name, 'opening_is_prior_closing', 'Working capital schedule %s: opening = closing of the period before' % _name,
         opening='%s%s.opening' % (WCS, _key), closing='%s%s.closing' % (WCS, _key))
    rule('wc-%s-days-in-range' % _name, 'ratio_in_range', 'Days of %s (%s) are inside the range the file states' % (_name, _days.upper()),
         num='bs.' + _key, den=_base, times='asm.days_in_year', low='rng.%s.low' % _days, high='rng.%s.high' % _days, unit='days')
    rule('wc-%s-from-days' % _name, 'figure_is_rate_times_base', 'Projected %s = the assumed days (%s) of %s' % (_name, _days.upper(), _base[3:]),
         figure='bs.' + _key, rate='asm.' + _days, base=_base, divide_by='asm.days_in_year', scope='projected', rate_is='days')

rule('db-debt-ties-to-balance-sheet', 'two_figures_tie', 'Debt schedule closing = current + long-term debt on the balance sheet',
     left='sch.debt.closing', right='bs.current_debt bs.long_term_debt')
rule('db-interest-ties-to-income-statement', 'two_figures_tie', 'Interest of the debt schedule = interest expense on the income statement',
     left='sch.debt.interest', right='is.interest_expense')
rule('db-schedule-rolls', 'roll_forward', 'The debt schedule rolls forward',
     opening='sch.debt.opening', additions='sch.debt.issuance', deductions='sch.debt.repayment', closing='sch.debt.closing')
rule('db-opening-is-prior-closing', 'opening_is_prior_closing', 'Debt schedule: opening = closing of the period before',
     opening='sch.debt.opening', closing='sch.debt.closing')
rule('db-interest-from-rate', 'figure_is_rate_times_base', 'Projected interest = the assumed rate on opening debt',
     figure='sch.debt.interest', rate='asm.interest_rate', base='sch.debt.opening', scope='projected')
rule('db-schedule-ties-to-cash-flow', 'two_figures_tie', 'Debt schedule issuance less repayment = the loan lines of the cash flow statement',
     left='sch.debt.issuance -sch.debt.repayment', right='cf.debt_issuance cf.debt_repayment')

rule('eq-issuance-ties-to-balance-sheet', 'two_figures_tie',
     'Change in common stock and paid-in capital = shares issued for cash, plus share-based pay where the file credits it there',
     left='bs.common_stock_apic -bs.common_stock_apic@-1', right='cf.equity_issuance ifapic:is.stock_comp', scope='from_second')
rule('eq-formation-ties', 'two_figures_tie', 'Equity raised at formation = opening equity capital of the first year',
     left='form.equity_raised_year0', right='sch.equity.opening', scope='first', requires='first_period_is_first_year')
rule('eq-schedule-rolls', 'roll_forward', 'The equity schedule rolls forward',
     opening='sch.equity.opening', additions='sch.equity.issuance ?sch.equity.stock_comp', deductions='', closing='sch.equity.closing')
rule('eq-opening-is-prior-closing', 'opening_is_prior_closing', 'Equity schedule: opening = closing of the period before',
     opening='sch.equity.opening', closing='sch.equity.closing')
rule('eq-schedule-ties-to-balance-sheet', 'two_figures_tie', 'Equity schedule closing = common stock and paid-in capital on the balance sheet',
     left='sch.equity.closing', right='bs.common_stock_apic')
rule('eq-schedule-ties-to-cash-flow', 'two_figures_tie', 'Equity schedule issuance = shares issued on the cash flow statement',
     left='sch.equity.issuance', right='cf.equity_issuance')

TAXABLE = 'sch.nol.taxable_income_before_nol|is.ebt'
rule('nl-beginning-is-zero', 'two_figures_tie', 'The loss carryforward starts at zero in the first year',
     left='sch.nol.opening', right='const.0', scope='first', requires='first_period_is_first_year')
rule('nl-generated-only-on-loss', 'zero_unless', 'A loss carryforward is added only in a period with a loss before tax',
     figure='sch.nol.generated', driver='is.ebt', driver_is='negative')
rule('nl-dta-ties-to-balance-sheet', 'two_figures_tie', 'Deferred tax asset of the loss schedule = deferred tax asset on the balance sheet',
     left='sch.nol.deferred_tax_asset', right='bs.deferred_tax_asset')
rule('nl-used-within-limit', 'at_most_share_of_base', 'Loss carryforward used is within the stated share of taxable income before the deduction',
     figure='sch.nol.used', share='asm.nol_limit_pct', base=TAXABLE)
rule('nl-balance-not-negative', 'sign_of_figure', 'The loss carryforward balance is never negative', sign='not negative', figures='sch.nol.closing')
rule('nl-used-within-available', 'at_most_share_of_base', 'Loss carryforward used is not more than the opening balance',
     figure='sch.nol.used', share='', base='sch.nol.opening')
rule('nl-tax-zero-on-loss', 'zero_unless', 'Tax expense is zero when taxable income is zero or less',
     figure='is.tax_expense', driver=TAXABLE + ' -sch.nol.used', driver_is='positive')
rule('nl-schedule-rolls', 'roll_forward', 'The loss schedule rolls forward',
     opening='sch.nol.opening', additions='sch.nol.generated', deductions='sch.nol.used', closing='sch.nol.closing')
rule('nl-opening-is-prior-closing', 'opening_is_prior_closing', 'Loss schedule: opening = closing of the period before',
     opening='sch.nol.opening', closing='sch.nol.closing')

BASE_OF = {'revenue': 'is.revenue', 'gross_profit': 'is.gross_profit', 'ebitda': 'is.ebitda', 'net_income': 'is.net_income',
           'fcf': 'cf.cash_from_operations cf.capex', 'total_debt': 'bs.current_debt bs.long_term_debt', 'interest_expense': 'is.interest_expense',
           'current_assets': 'bs.total_current_assets', 'current_liabilities': 'bs.total_current_liabilities'}
for _id, _title, _num, _den, _order in (
        ('net-income', 'Net income', 'net_income', '', 'upside highest'), ('ebitda', 'EBITDA', 'ebitda', '', 'upside highest'),
        ('free-cash-flow', 'Free cash flow (cash from operations less capital spending)', 'fcf', '', 'upside highest'),
        ('gross-margin', 'Gross margin', 'gross_profit', 'revenue', 'upside highest'), ('ebitda-margin', 'EBITDA margin', 'ebitda', 'revenue', 'upside highest'),
        ('net-margin', 'Net income margin', 'net_income', 'revenue', 'upside highest'),
        ('leverage', 'Leverage (total debt / EBITDA)', 'total_debt', 'ebitda', 'upside lowest'),
        ('coverage', 'Interest coverage (EBITDA / interest)', 'ebitda', 'interest_expense', 'upside highest'),
        ('liquidity', 'Liquidity (current assets / current liabilities)', 'current_assets', 'current_liabilities', 'upside highest')):
    rule('sc-' + _id, 'ordered_across_scenarios', '%s: %s' % (_title, 'upside > base > downside' if _order == 'upside highest' else 'upside < base < downside'),
         num=_num, den=_den, order=_order, base_num=BASE_OF[_num], base_den=BASE_OF.get(_den, ''))
rule('sc-balance-sheet-balances', 'two_figures_tie', 'Assets = liabilities + equity in the upside and the downside',
     left='scn.{s}.total_assets', right='scn.{s}.total_liabilities scn.{s}.total_equity', scope='projected', for_each='upside downside')
rule('sc-cash-ties', 'two_figures_tie', 'Ending cash = balance sheet cash in the upside and the downside',
     left='scn.{s}.cash_flow_ending_cash', right='scn.{s}.balance_sheet_cash', scope='projected', for_each='upside downside')

rule('fi-revenue-from-growth', 'figure_is_rate_times_base', 'Projected revenue = prior revenue grown by the assumed rate',
     figure='is.revenue', rate='asm.revenue_growth', base='is.revenue@-1', plus_one='yes', scope='projected')
for _key, _name in (('cogs', 'cost of sales'), ('sales_marketing', 'sales and marketing'), ('general_admin', 'general and administrative'),
                    ('research_development', 'research and development'), ('stock_comp', 'share-based pay')):
    rule('fi-%s-pct' % _key.replace('_', '-'), 'figure_is_rate_times_base', 'Projected %s = the assumed percent of revenue' % _name,
         figure='is.' + _key, rate='asm.%s_pct' % _key, base='is.revenue', scope='projected')

rule('cv-leverage', 'ratio_in_range', 'Covenant: total debt / EBITDA is not above the stated maximum',
     num='bs.current_debt bs.long_term_debt', den='is.ebitda', high='cov.debt_to_ebitda.max', warn='cov.debt_to_ebitda.warn', scope='projected',
     den_positive='yes', unit='x')
rule('cv-coverage', 'ratio_in_range', 'Covenant: EBITDA / interest is not below the stated minimum',
     num='is.ebitda', den='is.interest_expense', low='cov.interest_coverage.min', warn='cov.interest_coverage.warn', scope='projected',
     den_positive='yes', unit='x')
rule('cv-liquidity', 'ratio_in_range', 'Covenant: current assets / current liabilities is not below the stated minimum',
     num='bs.total_current_assets', den='bs.total_current_liabilities', low='cov.current_ratio.min', warn='cov.current_ratio.warn', scope='projected',
     den_positive='yes', unit='x')

rule('is-revenue-matches-source', 'two_figures_tie', 'Historical revenue = the source data', left='is.revenue', right='src.revenue', scope='historical')
rule('is-expenses-add-up', 'parts_add_up', 'Operating expense lines add up to total operating expenses', total='is.total_operating_expenses',
     parts='is.sales_marketing is.general_admin is.research_development is.stock_comp is.depreciation')
rule('is-gross-profit', 'parts_add_up', 'Revenue - cost of sales = gross profit', parts='is.revenue -is.cogs', total='is.gross_profit')
rule('is-ebit', 'parts_add_up', 'Gross profit - operating expenses = EBIT', parts='is.gross_profit -is.total_operating_expenses', total='is.ebit')
rule('is-ebitda', 'parts_add_up', 'EBIT + depreciation = EBITDA', parts='is.ebit is.depreciation', total='is.ebitda')
rule('is-ebt', 'parts_add_up', 'EBIT - interest = profit before tax', parts='is.ebit -is.interest_expense', total='is.ebt')
rule('is-net-income', 'parts_add_up', 'Profit before tax - tax = net income', parts='is.ebt -is.tax_expense', total='is.net_income')
rule('is-tax-from-rate', 'figure_is_rate_times_base', 'Tax expense = the assumed rate on taxable income after the loss deduction (zero when that is not positive)',
     figure='is.tax_expense', rate='asm.tax_rate', base=TAXABLE + ' -sch.nol.used', floor_zero='yes')
rule('is-revenue-change-in-range', 'ratio_in_range', 'Year-on-year change in revenue is inside the range the file states',
     num='is.revenue -is.revenue@-1', den='is.revenue@-1', low='rng.revenue_change.low', high='rng.revenue_change.high', scope='from_second', unit='percent')

rule('fa-schedule-rolls', 'roll_forward', 'The fixed asset schedule rolls forward',
     opening='sch.fixed_assets.opening', additions='sch.fixed_assets.capex', deductions='sch.fixed_assets.depreciation', closing='sch.fixed_assets.closing')
rule('fa-opening-is-prior-closing', 'opening_is_prior_closing', 'Fixed asset schedule: opening = closing of the period before',
     opening='sch.fixed_assets.opening', closing='sch.fixed_assets.closing')
rule('fa-schedule-ties-to-balance-sheet', 'two_figures_tie', 'Fixed asset schedule closing = net fixed assets on the balance sheet',
     left='sch.fixed_assets.closing', right='bs.ppe_net')
rule('fa-capex-from-rate', 'figure_is_rate_times_base', 'Projected capital spending = the assumed percent of revenue',
     figure='sch.fixed_assets.capex', rate='asm.capex_pct', base='is.revenue', scope='projected')
rule('fa-depreciation-from-rate', 'figure_is_rate_times_base', 'Projected depreciation = the assumed rate on opening net fixed assets',
     figure='sch.fixed_assets.depreciation', rate='asm.depreciation_rate', base='sch.fixed_assets.opening', scope='projected')

rule('sg-depreciation-add-back', 'sign_of_figure', 'Depreciation is added back (not negative) on the cash flow statement', sign='not negative', figures='cf.depreciation')
rule('sg-stock-comp-add-back', 'sign_of_figure', 'Share-based pay is added back (not negative) on the cash flow statement', sign='not negative', figures='cf.stock_comp')
rule('sg-change-receivables', 'sign_follows_change', 'A rise in receivables is a use of cash (opposite signs)',
     figure='cf.change_accounts_receivable', balance='bs.accounts_receivable', relation='opposite')
rule('sg-change-payables', 'sign_follows_change', 'A rise in payables is a source of cash (same sign)',
     figure='cf.change_accounts_payable', balance='bs.accounts_payable', relation='same')
rule('sg-capex', 'sign_of_figure', 'Capital spending is not positive on the cash flow statement', sign='not positive', figures='cf.capex')
rule('sg-debt-issuance', 'sign_of_figure', 'Loans drawn are not negative on the cash flow statement', sign='not negative', figures='cf.debt_issuance')
rule('sg-debt-repayment', 'sign_of_figure', 'Loans repaid are not positive on the cash flow statement', sign='not positive', figures='cf.debt_repayment')
rule('sg-dividends', 'sign_of_figure', 'Dividends are not positive on the cash flow statement', sign='not positive', figures='cf.dividends')

RULE_BY_ID = {entry['id']: entry for entry in RULES}
assert len(RULE_BY_ID) == len(RULES)
EQUATION_PARTS = ('two_figures_tie', 'parts_add_up', 'roll_forward', 'opening_is_prior_closing', 'figure_is_rate_times_base')
CAT_CODES = [code for code, _prefix, _title, _where in CATEGORIES]
HALF_A, HALF_B = CAT_CODES[:8], CAT_CODES[8:]
# Numbers that stand in fixed sentences of this level (the tax note and its source).
FIXED_NUMBERS = [80, 2017, 2018, 2020, 2025, 1120, 30, 199, 250, 172, 100]


# ---- general parts: numbers and text ------------------------------------------------------------------------------

def _sha(text: str) -> str:
    return hashlib.sha256(text.encode('utf-8')).hexdigest()


def is_num(value: object) -> bool:
    if isinstance(value, bool):
        return False
    if isinstance(value, int):
        return True
    return isinstance(value, Decimal) and value.is_finite()


def dec(value: object) -> Decimal:
    """A figure as a Decimal. A string is one this level wrote itself. A float is never accepted."""
    if isinstance(value, bool) or isinstance(value, float) or value is None:
        raise ValueError('not a decimal figure')
    try:
        number = Decimal(value)
    except (InvalidOperation, TypeError, ValueError):
        raise ValueError('not a decimal figure')
    if not number.is_finite():
        raise ValueError('not a finite figure')
    return number


def plain(value: Decimal) -> str:
    """The figure digit for digit, no exponent."""
    text = format(value, 'f')
    return '0' + text[2:] if text.startswith('-0') and not value else text


def money(value: Decimal) -> str:
    """For a line: thousands separated, at least two decimals, nothing rounded away."""
    value = dec(value)
    digits = max(2, -value.as_tuple().exponent)
    text = format(abs(value), ',.%df' % digits)
    if digits > 2:
        text = text.rstrip('0')
        text += '0' * max(0, 2 - len(text.partition('.')[2]))
    return ('-' if value < 0 else '') + text


def percent(value: Decimal) -> str:
    return plain((dec(value) * 100).normalize()) + '%'


def ratio_text(value: Decimal, places: int = 4) -> str:
    return plain(dec(value).quantize(Decimal(1).scaleb(-places)))


def labelled(prefix: str, texts: list) -> str:
    lines = ['%s%02d: %s' % (prefix, n, ' '.join(str(text).split())) for n, text in enumerate(texts, 1)]
    return '\n'.join(lines) + '\n' if lines else ''


def read_labelled(text: str) -> list:
    return re.findall(r'(?m)^([A-Z]{1,4}\d{1,4}): (.*)$', text)


def make_store(source: bytes, pieces: list, what: str) -> str:
    if not pieces:
        raise ValueError('there is nothing to store')
    if len({label for label, _text in pieces}) != len(pieces):
        raise ValueError('a label is used twice')
    rows = []
    for label, text in pieces:
        if not text or text.encode('utf-8') not in source:
            raise ValueError(f'{label} is not in {what} byte for byte; it cannot be quoted')
        rows.append('  ' + json.dumps({'id': label, 'text': text, 'sha256': _sha(text)}, ensure_ascii=False))
    return '{"source_sha256": "%s",\n "pieces": [\n%s\n ]}\n' % (hashlib.sha256(source).hexdigest(), ',\n'.join(rows))


def store_pieces(store: object) -> dict:
    pieces = store.get('pieces') if isinstance(store, dict) else None
    if not isinstance(pieces, list):
        raise ValueError('the store was not read')
    return {piece['id']: piece['text'] for piece in pieces if isinstance(piece, dict)}


def quoted(texts: list, store: object) -> list:
    known: dict = {}
    for label, text in store_pieces(store).items():
        known.setdefault(text, label)
    picks, seen, unknown = [], set(), 0
    for text in texts:
        if text in seen:
            continue
        seen.add(text)
        label = known.get(text)
        if label is None:
            unknown += 1
            label = f'NOT-IN-STORE-{unknown}'
        picks.append({'id': label, 'text': text})
    return picks


def after(marker: str, text: str) -> list:
    return [line[len(marker):] for line in text.split('\n') if line.startswith(marker)]


def pick_ids(value: object) -> list:
    if isinstance(value, dict):
        value = [value]
    if not isinstance(value, list):
        return []
    return [item['id'] for item in value if isinstance(item, dict) and isinstance(item.get('id'), str)]


# a number is not read out of a word such as FY2027E or K01, or out of the later parts of a date
_NUMBER = re.compile(r'(?<![A-Za-z\d.,-])-?\d[\d,]*(?:\.\d+)?%?(?![A-Za-z\d])')


def number_tokens(text: str) -> list:
    """(value, decimal places written, written as a percent) for every number written in a text."""
    found = []
    for raw in _NUMBER.findall(text):
        body = raw.rstrip('%').replace(',', '')
        try:
            found.append((Decimal(body), len(body.partition('.')[2]), raw.endswith('%')))
        except InvalidOperation:
            continue
    return found


def source_numbers(value: object, into: list) -> None:
    if isinstance(value, bool) or value is None or isinstance(value, float):
        return
    if isinstance(value, (int, Decimal)):
        into.append(Decimal(value))
    elif isinstance(value, str):
        into.extend(number for number, _places, _percent in number_tokens(value))
    elif isinstance(value, dict):
        into.append(Decimal(len(value)))
        for key, inner in value.items():
            source_numbers(key, into)
            source_numbers(inner, into)
    elif isinstance(value, list):
        into.append(Decimal(len(value)))
        for inner in value:
            source_numbers(inner, into)


def unsourced_numbers(text: str, sources: list) -> list:
    """No figure without a source: every number written in the text is, at the precision it is written, a number of
    one of the sources (a percent may be held there as a fraction)."""
    import bisect
    numbers: list = []
    for source in sources:
        source_numbers(source, numbers)
    numbers = sorted(set(numbers))

    def has(value: Decimal, slack: Decimal) -> bool:
        at = bisect.bisect_left(numbers, value - slack)
        return at < len(numbers) and numbers[at] <= value + slack
    missing = []
    for value, places, is_percent in number_tokens(text):
        slack = Decimal(5).scaleb(-places - 1)
        if has(value, slack) or has(-value, slack) or (is_percent and has(value / 100, slack / 100)):
            continue
        missing.append(plain(value))
    return missing


# ---- the starter file ---------------------------------------------------------------------------------------------

def load(raw: bytes) -> tuple:
    try:
        data = json.loads(raw.decode('utf-8'), parse_float=Decimal)
    except (ValueError, UnicodeDecodeError) as error:
        return None, 'the starter file is not JSON: %s' % str(error)[:120]
    if not isinstance(data, dict):
        return None, 'the starter file is not one JSON object'
    return data, ''


def period_labels(data: dict) -> list:
    periods = data.get('periods')
    if not isinstance(periods, list) or len(periods) < 2:
        return []
    labels = [entry.get('label') if isinstance(entry, dict) else None for entry in periods]
    if not all(isinstance(label, str) and label.strip() for label in labels) or len(set(labels)) != len(labels):
        return []
    if not all(entry.get('kind') in ('historical', 'projected') for entry in periods):
        return []
    kinds = [entry['kind'] for entry in periods]
    return labels if kinds == sorted(kinds) else []   # historical before projected


def series_ok(values: object, count: int) -> bool:
    return isinstance(values, list) and len(values) == count and all(is_num(value) for value in values)


def statement_lines(data: dict, statement: str) -> list:
    block = (data.get('statements') or {}).get(statement) if isinstance(data.get('statements'), dict) else None
    lines = block.get('lines') if isinstance(block, dict) else None
    return lines if isinstance(lines, list) else []


def line_fates(data: dict, count: int) -> list:
    """Every line of every statement, with what can be said about it before any model is asked."""
    rows = []
    for statement in STATEMENTS:
        lines = statement_lines(data, statement)
        keys = [line.get('key') for line in lines if isinstance(line, dict)]
        for number, line in enumerate(lines, 1):
            label = line.get('label') if isinstance(line, dict) and isinstance(line.get('label'), str) else ''
            key = line.get('key') if isinstance(line, dict) else None
            if not isinstance(line, dict) or not series_ok(line.get('values'), count):
                fate = 'unusable values'
            elif key is None:
                fate = 'no key' if label.strip() else 'unusable values'
            elif key not in CANON[statement]:
                fate = 'unknown key'
            elif keys.count(key) > 1:
                fate = 'duplicate key'
            else:
                fate = 'stated key'
            rows.append({'statement': statement, 'row': number, 'label': label, 'key': key if isinstance(key, str) else '', 'fate': fate})
    return rows


SCHEDULE_LINES = {'fixed_assets': ('opening', 'capex', 'depreciation', 'closing'), 'debt': ('opening', 'issuance', 'repayment', 'closing', 'interest'),
                  'retained_earnings': ('opening', 'net_income', 'stock_comp', 'dividends', 'adjustments', 'closing'),
                  'equity': ('opening', 'issuance', 'stock_comp', 'closing'),
                  'nol': ('opening', 'generated', 'used', 'closing', 'taxable_income_before_nol', 'deferred_tax_asset')}
WC_ACCOUNTS = ('accounts_receivable', 'inventory', 'accounts_payable')


def check_input(raw: bytes) -> dict:
    """Is the starter file usable. Names every problem; fixes none."""
    data, error = load(raw)
    problems: list = []

    def problem(where: str, kind: str, detail: str) -> None:
        problems.append({'where': where, 'kind': kind, 'detail': detail})
    if data is None:
        problem('file', 'unreadable', error)
        return {'readable': False, 'usable': False, 'problems': problems, 'problem_count': 1}
    labels = period_labels(data)
    usable = bool(labels)
    if not labels:
        problem('periods', 'missing', 'periods must be a list of at least two, each with its own label and a kind (historical or projected), historical first')
    count = len(labels)
    for name in ('currency', 'units'):
        if not isinstance(data.get(name), str) or not data[name].strip():
            problem(name, 'missing', 'the file does not state its ' + name)
    if not is_num(data.get('tolerance')) or data['tolerance'] < 0:
        problem('tolerance', 'missing', 'no tolerance is stated; 0 is used, so figures must agree exactly')
    for statement, title in STATEMENTS.items():
        if not statement_lines(data, statement):
            usable = False
            problem(statement, 'missing', 'the %s has no lines' % title)
    for row in line_fates(data, count) if labels else []:
        where = '%s line %d %s' % (STATEMENTS[row['statement']], row['row'], json.dumps(row['label']))
        if row['fate'] == 'unusable values':
            problem(where, 'not-a-number', 'the line needs a label and one number per period; it is left out of every rule')
        elif row['fate'] == 'unknown key':
            problem(where, 'not-known', 'the key %s is not a standard line of this statement; the line is left out of every rule' % json.dumps(row['key']))
        elif row['fate'] == 'duplicate key':
            problem(where, 'duplicate', 'the key %s is stated on more than one line; none of them is used' % json.dumps(row['key']))
    schedules = data.get('schedules') if isinstance(data.get('schedules'), dict) else {}
    for name, lines in SCHEDULE_LINES.items():
        block = schedules.get(name)
        if not isinstance(block, dict):
            problem('schedules.' + name, 'missing', 'the %s schedule is not in the file; the rules that need it are not checked' % name.replace('_', ' '))
            continue
        for line in lines:
            if line in block and not series_ok(block[line], count):
                problem('schedules.%s.%s' % (name, line), 'not-a-number', 'needs one number per period; it is left out of every rule')
    wc = schedules.get('working_capital')
    if not isinstance(wc, dict):
        problem('schedules.working_capital', 'missing', 'the working capital schedule is not in the file; the rules that need it are not checked')
    else:
        for account in WC_ACCOUNTS:
            for side in ('opening', 'closing'):
                if not series_ok((wc.get(account) or {}).get(side) if isinstance(wc.get(account), dict) else None, count):
                    problem('schedules.working_capital.%s.%s' % (account, side), 'missing', 'needs one number per period; the rules that need it are not checked')
    return {'readable': True, 'usable': usable, 'problems': problems, 'problem_count': len(problems), 'periods': count,
            'statement_lines': sum(len(statement_lines(data, statement)) for statement in STATEMENTS)}


# ---- lines without a stated key: what a model is asked, and how its pick is checked ----------------------------------

def label_lines(raw: bytes) -> str:
    """One labelled line per statement line that has no key: its label and which statement it stands in."""
    data, _error = load(raw)
    labels = period_labels(data or {})
    texts = ['%s (a line of the %s)' % (' '.join(row['label'].split()), STATEMENTS[row['statement']])
             for row in (line_fates(data, len(labels)) if labels else []) if row['fate'] == 'no key']
    return labelled('L', texts) or 'L00: (every usable line has a stated key)\n'


def canon_text(statement: str, key: str) -> str:
    return '%s, standard line "%s": %s' % (STATEMENTS[statement], key.replace('_', ' '), CANON[statement][key])


def missing_canon(data: dict, count: int) -> list:
    stated = {(row['statement'], row['key']) for row in line_fates(data, count) if row['fate'] in ('stated key', 'duplicate key')}
    unkeyed = {row['statement'] for row in line_fates(data, count) if row['fate'] == 'no key'}
    return [(statement, key) for statement in STATEMENTS for key in CANON[statement] if statement in unkeyed and (statement, key) not in stated]


def canon_lines(raw: bytes) -> str:
    """The standard lines that a statement with an unkeyed line still lacks: what such a line could be."""
    data, _error = load(raw)
    labels = period_labels(data or {})
    texts = [canon_text(statement, key) for statement, key in (missing_canon(data, len(labels)) if labels else [])]
    return labelled('K', texts) or 'K00: (no standard line is missing where a line has no key)\n'


def real_pieces(store: object) -> dict:
    return {label: text for label, text in store_pieces(store).items() if not label.endswith('00')}


def line_slot(number: int, labels_store: object, canon_store: object) -> str:
    """Slot k of n: the label of unkeyed line k, pasted by id; EMPTY-SLOT and the answer when there is none."""
    labels, canon = real_pieces(labels_store), real_pieces(canon_store)
    label = 'L%02d' % number
    if label not in labels or not canon:
        return EMPTY_SLOT + '\n' + NO_LINE + '\n'
    return 'Line: %s\n' % labels[label]


def slots_quoted(slots: list, labels_store: object) -> dict:
    lines = [line for slot in slots for line in after('Line: ', slot)]
    picks = quoted(lines, labels_store)
    return {'picks': picks, 'quotes': len(picks)}


def collect_picks(labels_store: object, canon_store: object, answers: list) -> dict:
    """What each room said about one unkeyed line. A pick is only a suggestion until the arithmetic confirms it."""
    labels, canon = real_pieces(labels_store), real_pieces(canon_store)
    reverse = {canon_text(statement, key): (statement, key) for statement in STATEMENTS for key in CANON[statement]}
    rows = []
    for number, answer in enumerate(answers, 1):
        label = 'L%02d' % number
        if label not in labels:
            continue
        said = answer.get('line') if isinstance(answer, dict) else None
        ids = pick_ids(answer.get('key')) if isinstance(answer, dict) and said == 'yes' else []
        picked = reverse.get(canon.get(ids[0], '')) if len(ids) == 1 else None
        rows.append({'label_id': label, 'line': labels[label], 'said': said if said in ('yes', 'none') else 'no answer',
                     'key_id': ids[0] if picked else '', 'statement': picked[0] if picked else '', 'key': picked[1] if picked else ''})
    not_asked = [label for label in labels if int(label[1:]) > len(answers)]
    return {'rows': rows, 'not_asked': not_asked, 'asked': len(rows), 'picked': sum(1 for row in rows if row['key'])}


def _strings(value: object) -> object:
    """The same structure with every figure written as a plain decimal string."""
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, Decimal)):
        return plain(Decimal(value))
    if isinstance(value, dict):
        return {key: _strings(inner) for key, inner in value.items()}
    if isinstance(value, list):
        return [_strings(inner) for inner in value]
    return value


def _schedule_series(data: dict, path: str, count: int):
    node = data.get('schedules') if isinstance(data.get('schedules'), dict) else {}
    for part in path.split('.'):
        node = node.get(part) if isinstance(node, dict) else None
    return [Decimal(value) for value in node] if series_ok(node, count) else None


def confirm_pick(data: dict, statement: str, key: str, values: list, stated: dict, tolerance: Decimal, count: int) -> tuple:
    """Is this line really `key`? Arithmetic only the right pick satisfies: every sum of the statement that the key
    takes part in and that can be worked out holds with the line and not without it; and where a schedule carries
    the same figure, the two are equal in every period."""
    if all(value == 0 for value in values):
        return False, 'the line is zero in every period, so no sum can tell it apart'
    proofs = []
    for total, parts in STRUCTURE[statement]:
        terms = [(-1 if part.startswith('-') else 1, part.lstrip('-')) for part in parts.split()]
        names = [name for _coef, name in terms] + [total]
        if key not in names or any(name != key and name not in stated for name in names):
            continue
        get = lambda name, i: values[i] if name == key else stated[name][i]
        gaps = [sum(coef * get(name, i) for coef, name in terms) - get(total, i) for i in range(count)]
        if any(abs(gap) > tolerance for gap in gaps):
            return False, 'with this line as "%s" the sum for "%s" does not hold' % (key.replace('_', ' '), total.replace('_', ' '))
        proofs.append('the sum for "%s" holds with it and not without it' % total.replace('_', ' '))
    if not proofs:
        return False, 'no sum of the statement could be worked out to test it'
    cross = CROSS.get((statement, key))
    if cross:
        other = _schedule_series(data, cross[1], count)
        if other is not None:
            if any(abs(values[i] - cross[0] * other[i]) > tolerance for i in range(count)):
                return False, 'the sums hold, but the line does not equal %s of the schedules' % cross[1].replace('_', ' ').replace('.', ' ')
            proofs.append('it equals %s of the schedules' % cross[1].replace('_', ' ').replace('.', ' '))
    return True, '; '.join(proofs)


def build_model(raw: bytes, input_check: object, picks: object) -> dict:
    """The starter file with every statement line under its standard key: stated keys as they are, a model's pick only
    when the arithmetic confirms it. Every line gets one fate. Nothing is changed in any figure."""
    data, _error = load(raw)
    if not isinstance(input_check, dict) or not input_check.get('usable') or data is None:
        return {'ran': 'no', 'why': 'the starter file is not usable', 'lines': [], 'statements': {}, 'unresolved': []}
    labels = period_labels(data)
    count = len(labels)
    tolerance = Decimal(data['tolerance']) if is_num(data.get('tolerance')) and data['tolerance'] >= 0 else Decimal(0)
    fates = line_fates(data, count)
    stated = {statement: {} for statement in STATEMENTS}
    for row in fates:
        if row['fate'] == 'stated key':
            stated[row['statement']][row['key']] = [Decimal(v) for v in statement_lines(data, row['statement'])[row['row'] - 1]['values']]
    unkeyed = [row for row in fates if row['fate'] == 'no key']
    pick_rows = {entry['label_id']: entry for entry in (picks or {}).get('rows') or []} if isinstance(picks, dict) else {}
    chosen = [(entry['statement'], entry['key']) for entry in pick_rows.values() if entry.get('key')]
    statements = {statement: {key: {'values': [plain(v) for v in values], 'origin': 'stated key'} for key, values in stated[statement].items()}
                  for statement in STATEMENTS}
    for number, row in enumerate(unkeyed, 1):
        entry = pick_rows.get('L%02d' % number)
        values = [Decimal(v) for v in statement_lines(data, row['statement'])[row['row'] - 1]['values']]
        if entry is None:
            row.update(fate='not asked', why='more lines without a key than this level asks about')
        elif not entry['key']:
            row.update(fate='no pick', why='no standard line was picked for it')
        elif entry['statement'] != row['statement']:
            row.update(fate='unconfirmed pick', picked=entry['key'], why='the pick is a line of another statement')
        elif chosen.count((entry['statement'], entry['key'])) > 1:
            row.update(fate='unconfirmed pick', picked=entry['key'], why='the same standard line was picked for more than one line')
        elif entry['key'] in stated[row['statement']]:
            row.update(fate='unconfirmed pick', picked=entry['key'], why='that standard line is already stated by key')
        else:
            good, how = confirm_pick(data, row['statement'], entry['key'], values, stated[row['statement']], tolerance, count)
            if good:
                row.update(fate='confirmed pick', key=entry['key'], why=how)
                statements[row['statement']][entry['key']] = {'values': [plain(v) for v in values], 'origin': 'confirmed pick'}
            else:
                row.update(fate='unconfirmed pick', picked=entry['key'], why=how)
    for row in fates:
        row.setdefault('why', '')
    rest = {name: _strings(data.get(name)) for name in ('schedules', 'assumptions', 'ranges', 'covenants', 'scenarios', 'source_data', 'formation', 'monthly')
            if isinstance(data.get(name), dict)}
    blocks = {'the file': {'currency': data.get('currency'), 'units': data.get('units')}}
    for statement, title in STATEMENTS.items():
        block = data['statements'].get(statement)
        blocks['the ' + title] = {'currency': block.get('currency'), 'units': block.get('units')}
    for name, block in (data.get('schedules') or {}).items() if isinstance(data.get('schedules'), dict) else []:
        if isinstance(block, dict):
            blocks['the %s schedule' % name.replace('_', ' ')] = {'currency': block.get('currency'), 'units': block.get('units')}
    if isinstance(data.get('assumptions'), dict):
        blocks['the assumptions'] = {'currency': data['assumptions'].get('currency'), 'units': data['assumptions'].get('units')}
    return {'ran': 'yes', 'company': str(data.get('company') or ''), 'currency': data.get('currency') if isinstance(data.get('currency'), str) else '',
            'units': data.get('units') if isinstance(data.get('units'), str) else '', 'tolerance': plain(tolerance),
            'tolerance_stated': 'yes' if is_num(data.get('tolerance')) and data['tolerance'] >= 0 else 'no',
            'periods': [{'label': label, 'kind': entry['kind']} for label, entry in zip(labels, data['periods'])],
            'first_period_is_first_year': 'yes' if data.get('first_period_is_first_year') is True else 'no',
            'blocks': blocks, 'statements': statements, 'lines': fates,
            'unresolved': [row for row in fates if row['fate'] not in ('stated key', 'confirmed pick')], 'rest': rest}


def model_gate(raw: bytes, picks: object, model: object) -> dict:
    """Every line of the file has exactly one fate, the fates add up to the file, and every figure the model holds
    under a key is the figure of that line in the starter file, digit for digit. Written apart from build_model."""
    data, _error = load(raw)
    if not isinstance(model, dict) or model.get('ran') != 'yes':
        return {'ok': True, 'ran': 'no', 'wrong': [], 'lines': 0, 'by_fate': [], 'figures_compared': 0}
    wrong = []
    in_file = [(statement, number, line) for statement in STATEMENTS for number, line in enumerate(statement_lines(data, statement), 1)]
    rows = model.get('lines') or []
    if [(row.get('statement'), row.get('row')) for row in rows] != [(statement, number) for statement, number, _line in in_file]:
        wrong.append('the lines of the model are not the lines of the file, each once, in order')
    allowed = ('stated key', 'confirmed pick', 'unconfirmed pick', 'no pick', 'not asked', 'unknown key', 'duplicate key', 'unusable values')
    if any(row.get('fate') not in allowed for row in rows):
        wrong.append('a line has no fate')
    compared, used = 0, set()
    for row, (statement, _number, line) in zip(rows, in_file):
        if row.get('fate') not in ('stated key', 'confirmed pick'):
            continue
        if row['fate'] == 'stated key' and line.get('key') != row.get('key'):
            wrong.append('%s line %d is held under a key the file does not state for it' % (statement, row['row']))
        if (statement, row.get('key')) in used:
            wrong.append('%s: the key %s is held twice' % (statement, row.get('key')))
        used.add((statement, row.get('key')))
        held = ((model.get('statements') or {}).get(statement) or {}).get(row.get('key')) or {}
        want = [format(Decimal(value), 'f') for value in line['values']]
        compared += len(want)
        if [format(Decimal(text), 'f') for text in held.get('values') or []] != want:
            wrong.append('%s "%s": the figures held are not the figures of the file' % (statement, row.get('key')))
    held_keys = {(statement, key) for statement, keys in (model.get('statements') or {}).items() for key in keys}
    if held_keys != used:
        wrong.append('the model holds a key that no line of the file gives it')
    by_fate = [{'fate': fate, 'lines': sum(1 for row in rows if row.get('fate') == fate)} for fate in allowed]
    return {'ok': not wrong, 'ran': 'yes', 'wrong': wrong, 'lines': len(in_file), 'by_fate': by_fate, 'figures_compared': compared}


# ---- operands -----------------------------------------------------------------------------------------------------

class Missing(Exception):
    """An operand the file does not give. The rule is then not checked, which is a known failure."""


class Model:
    def __init__(self, model: dict):
        self.m = model
        self.labels = [entry['label'] for entry in model['periods']]
        self.kinds = [entry['kind'] for entry in model['periods']]
        self.first_projected = self.kinds.index('projected') if 'projected' in self.kinds else len(self.kinds)
        self.tolerance = dec(model['tolerance'])
        self.rest = model.get('rest') or {}
        self.fallbacks: list = []

    def scope(self, name: str) -> list:
        n = len(self.labels)
        if name == 'projected':
            return list(range(self.first_projected, n))
        if name == 'historical':
            return list(range(self.first_projected))
        if name == 'from_second':
            return list(range(1, n))
        if name == 'first':
            return [0]
        if name == 'monthly':
            return [i for i, label in enumerate(self.labels) if isinstance((self.rest.get('monthly') or {}).get(label), dict)]
        return list(range(n))

    def _series(self, values: object, what: str, i: int) -> Decimal:
        if not isinstance(values, list) or len(values) != len(self.labels):
            raise Missing(what + ' is not in the file')
        try:
            return dec(values[i])
        except ValueError:
            raise Missing(what + ' is not a figure in every period')

    def value(self, ref: str, i: int) -> Decimal:
        """One figure of one period."""
        if i < 0:
            raise Missing('there is no period before ' + self.labels[0])
        head, _dot, tail = ref.partition('.')
        what = name_of(ref)
        if head in SHORT:
            held = (self.m['statements'].get(SHORT[head]) or {}).get(tail)
            if held is None:
                raise Missing('no line of the %s is stated or confirmed as "%s"' % (STATEMENTS[SHORT[head]], tail.replace('_', ' ')))
            return self._series(held['values'], what, i)
        if head == 'const':
            return dec(tail)
        if head == 'sch':
            node = self.rest.get('schedules') or {}
            schedule = tail.split('.')[0]
            if not isinstance(node.get(schedule), dict):
                raise Missing('the %s schedule is not in the file' % schedule.replace('_', ' '))
            for part in tail.split('.'):
                node = node.get(part) if isinstance(node, dict) else None
            return self._series(node, what, i)
        if head == 'scn':
            scenario, key = tail.split('.')
            node = ((self.rest.get('scenarios') or {}).get(scenario) or {}).get(key) if isinstance((self.rest.get('scenarios') or {}).get(scenario), dict) else None
            at = i - self.first_projected
            if not isinstance(node, list) or len(node) != len(self.labels) - self.first_projected or at < 0:
                raise Missing(what + ' is not in the file for every projected period')
            try:
                return dec(node[at])
            except ValueError:
                raise Missing(what + ' is not a figure')
        if head == 'mon':
            node = ((self.rest.get('monthly') or {}).get(self.labels[i]) or {}).get(tail)
            if not isinstance(node, list) or not node:
                raise Missing('the file gives no monthly figures for ' + self.labels[i])
            try:
                return dec(node[-1])
            except ValueError:
                raise Missing(what + ' is not a figure')
        block = {'asm': 'assumptions', 'rng': 'ranges', 'cov': 'covenants', 'src': 'source_data', 'form': 'formation'}[head]
        node = self.rest.get(block)
        for part in tail.split('.'):
            node = node.get(part) if isinstance(node, dict) else None
        if isinstance(node, dict):   # one figure per period label
            node = node.get(self.labels[i])
            what += ' for ' + self.labels[i]
        try:
            return dec(node)
        except ValueError:
            raise Missing('the file states no ' + what)

    def terms(self, text: str, i: int) -> list:
        """[(name, signed amount)] for a list of terms in period i."""
        out = []
        convention = (self.rest.get('assumptions') or {}).get('stock_comp_credited_to')
        for term in text.split():
            coef = -1 if term.startswith('-') else 1
            term = term.lstrip('-')
            optional = term.startswith('?')
            term = term.lstrip('?')
            if term.startswith(('ifre:', 'ifapic:')):
                wanted, term = term.split(':', 1)
                if convention not in ('retained_earnings', 'apic'):
                    raise Missing('the assumptions do not say whether share-based pay is credited to retained earnings or to paid-in capital')
                if convention != {'ifre': 'retained_earnings', 'ifapic': 'apic'}[wanted]:
                    continue
            ref, _at, offset = term.partition('@')
            at = i + (int(offset) if offset else 0)
            choices = ref.split('|')
            for position, choice in enumerate(choices):
                try:
                    amount = self.value(choice, at)
                except Missing:
                    if position + 1 < len(choices):
                        continue
                    if optional:
                        amount = None
                        break
                    raise
                if position:
                    note = '%s is not stated; %s was used in its place' % (name_of(choices[0]), name_of(choice))
                    if note not in self.fallbacks:
                        self.fallbacks.append(note)
                ref = choice
                break
            if amount is None:
                continue
            out.append((('prior-period ' if offset else '') + name_of(ref), coef * amount))
        return out


def name_of(ref: str) -> str:
    head, _dot, tail = ref.partition('.')
    words = tail.replace('_', ' ')
    if head in SHORT:
        return '%s (%s)' % (words, STATEMENTS[SHORT[head]])
    if head == 'sch':
        parts = tail.split('.')
        return '%s (%s schedule)' % (' '.join(parts[1:]).replace('_', ' '), parts[0].replace('_', ' '))
    if head == 'scn':
        return '%s (%s scenario)' % (tail.split('.')[1].replace('_', ' '), tail.split('.')[0])
    if head == 'const':
        return 'zero' if tail == '0' else tail
    if head == 'mon':
        return 'last monthly ' + words
    return {'asm': 'assumed ', 'rng': 'range ', 'cov': 'covenant ', 'src': 'source ', 'form': 'formation '}[head] + words.replace('.', ' ')


def side_name(text: str) -> str:
    """A list of terms in words (the names only, with their signs)."""
    names = []
    for term in text.split():
        sign = ' - ' if term.startswith('-') else ' + '
        term = term.lstrip('-?')
        note = ''
        if term.startswith(('ifre:', 'ifapic:')):
            term = term.split(':', 1)[1]
            note = ' where credited there'
        ref, _at, offset = term.partition('@')
        names.append(sign + ('prior-period ' if offset else '') + name_of(ref.split('|')[0]) + note)
    joined = ''.join(names)
    return joined[3:] if joined.startswith(' + ') else '-' + joined[3:]


# ---- the general parts ----------------------------------------------------------------------------------------------

def _result(entry: dict, model: Model, rows: list, not_checked: list, terms: list, facts: dict) -> dict:
    """The common end of every part: counts, status, and the one line of the report."""
    failed = [row for row in rows if row['holds'] == 'no']
    status = 'does not hold' if failed else ('not checked' if not_checked or not rows else 'holds')
    reason = ''
    if status == 'not checked':
        reason = not_checked[0]['why'] if not_checked else facts.get('nothing', 'there is no period to check it in')
        if len({item['why'] for item in not_checked}) > 1:
            reason += ' (and %d more of this kind)' % (len({item['why'] for item in not_checked}) - 1)
    difference_sum = sum((dec(row['difference']) for row in rows if 'difference' in row), Decimal(0))
    out = {'rule': entry['id'], 'category': entry['category'], 'part': entry['part'], 'title': entry['title'], 'status': status, 'reason': reason,
           'evaluated': 'yes' if rows else 'no', 'checked': len(rows), 'failed': len(failed), 'unchecked': len(not_checked),
           'held_count': len(rows) - len(failed), 'other_reasons': max(0, len({item['why'] for item in not_checked}) - 1),
           'tolerance': plain(model.tolerance), 'periods': rows, 'not_checked': not_checked, 'terms': terms, 'difference_sum': plain(difference_sum),
           'fallbacks': list(model.fallbacks)}
    out.update({key: value for key, value in facts.items() if key != 'nothing'})
    title = entry['title']
    if status == 'holds':
        shown = [row['shown'] for row in rows if row.get('shown')]
        where = '%d checked' % len(rows) if entry['part'] in ('sign_of_figure', 'labels_agree', 'label_stated') else \
            'Checked in %d %s (%s)' % (len(rows), 'period' if len(rows) == 1 else 'periods', _span(rows))
        line = 'Holds: %s. %s%s.' % (title, where, (': ' + '; '.join(shown)) if shown else '')
        if facts.get('warning'):
            line += ' WARNING BAND: %s.' % facts['warning']
    elif status == 'does not hold':
        line = 'DOES NOT HOLD: %s. %s.' % (title, '; '.join(row['finding'] for row in failed))
        if len(rows) > len(failed):
            line += ' It holds in the other %d checked.' % (len(rows) - len(failed))
        if not_checked:
            line += ' Not checked in %d more: %s.' % (len(not_checked), not_checked[0]['why'])
    else:
        line = 'NOT CHECKED: %s: %s.' % (title, reason)
    out['line'] = ' '.join(line.split())
    return out


def _span(rows: list) -> str:
    names = [row['period'] for row in rows]
    return names[0] if len(set(names)) == 1 else '%s to %s' % (names[0], names[-1])


def _equation(entry: dict, model: Model, left: str, right: str, scope: str, left_is: str = '', right_is: str = '') -> dict:
    """left terms = right terms in every period of the scope, within the file's tolerance. The signed terms are kept so
    that the engine's lock can add them up again."""
    settings = entry['settings']
    if settings.get('requires') == 'first_period_is_first_year' and model.m.get('first_period_is_first_year') != 'yes':
        return _result(entry, model, [], [{'period': model.labels[0], 'why': "the file does not say that its first period is the company's first year"}], [], {})
    rows, not_checked, terms = [], [], []
    variants = settings.get('for_each', '').split() or ['']
    for variant in variants:
        for i in model.scope(scope):
            period = (variant + ' ' if variant else '') + model.labels[i]
            try:
                lhs, rhs = model.terms(left.replace('{s}', variant), i), model.terms(right.replace('{s}', variant), i)
            except Missing as missing:
                not_checked.append({'period': period, 'why': str(missing)})
                continue
            total_left, total_right = sum((a for _n, a in lhs), Decimal(0)), sum((a for _n, a in rhs), Decimal(0))
            gap = total_left - total_right
            for side, items in (('left', lhs), ('right', rhs)):
                for name, amount in items:
                    terms.append({'period': period, 'side': side, 'name': name, 'amount': plain(amount), 'signed': plain(amount if side == 'left' else -amount)})
            rows.append({'period': period, 'left': plain(total_left), 'right': plain(total_right), 'difference': plain(gap),
                         'holds': 'yes' if abs(gap) <= model.tolerance else 'no', 'shown': '%s %s' % (period, money(total_left)),
                         'finding': '%s: %s is %s, %s is %s, difference %s' % (period, left_is or side_name(left.replace('{s}', variant)), money(total_left),
                                                                              right_is or side_name(right.replace('{s}', variant)), money(total_right), money(gap))})
    nothing = 'the file gives no monthly figures' if scope == 'monthly' else 'there is no period to check it in'
    return _result(entry, model, rows, not_checked, terms, {'left_is': left_is or side_name(left.replace('{s}', 'scenario')), 'right_is': right_is or side_name(right.replace('{s}', 'scenario')), 'nothing': nothing})


def two_figures_tie(entry: dict, model: Model) -> dict:
    s = entry['settings']
    return _equation(entry, model, s['left'], s['right'], s.get('scope', 'all'))


def parts_add_up(entry: dict, model: Model) -> dict:
    s = entry['settings']
    return _equation(entry, model, s['parts'], s['total'], s.get('scope', 'all'))


def roll_forward(entry: dict, model: Model) -> dict:
    s = entry['settings']
    deductions = ' '.join(('?-' + term[1:]) if term.startswith('?') else '-' + term for term in s['deductions'].split())
    deductions = deductions.replace('?-', '-?')
    return _equation(entry, model, ' '.join(part for part in (s['opening'], s['additions'], deductions) if part), s['closing'], s.get('scope', 'all'))


def opening_is_prior_closing(entry: dict, model: Model) -> dict:
    s = entry['settings']
    return _equation(entry, model, s['opening'], s['closing'] + '@-1', 'from_second')


def figure_is_rate_times_base(entry: dict, model: Model) -> dict:
    """figure = rate x base; with plus_one, (1 + rate) x base; with divide_by, rate x base / that; with floor_zero,
    zero when the base is not positive. Nothing is rounded: the difference is shown and held to the tolerance."""
    s = entry['settings']
    rows, not_checked, terms = [], [], []
    for i in model.scope(s.get('scope', 'all')):
        period = model.labels[i]
        try:
            figure = sum((a for _n, a in model.terms(s['figure'], i)), Decimal(0))
            rate = model.value(s['rate'], i)
            base = sum((a for _n, a in model.terms(s['base'], i)), Decimal(0))
            divide = model.value(s['divide_by'], i) if s.get('divide_by') else Decimal(1)
        except Missing as missing:
            not_checked.append({'period': period, 'why': str(missing)})
            continue
        if divide == 0:
            not_checked.append({'period': period, 'why': name_of(s['divide_by']) + ' is zero'})
            continue
        factor = (1 + rate) if s.get('plus_one') else rate
        expected = Decimal(0) if s.get('floor_zero') and base <= 0 else factor * base / divide
        gap = figure - expected
        rate_shown = ('%s days' % plain(rate)) if s.get('rate_is') == 'days' else percent(rate)
        terms += [{'period': period, 'side': 'left', 'name': name_of(s['figure']), 'amount': plain(figure), 'signed': plain(figure)},
                  {'period': period, 'side': 'right', 'name': 'rate x base', 'amount': plain(expected), 'signed': plain(-expected)}]
        rows.append({'period': period, 'left': plain(figure), 'right': plain(expected), 'difference': plain(gap), 'rate': plain(rate), 'base': plain(base),
                     'holds': 'yes' if abs(gap) <= model.tolerance else 'no', 'shown': '%s %s (%s on %s)' % (period, money(figure), rate_shown, money(base)),
                     'finding': '%s: the figure is %s, %s on %s gives %s, difference %s' % (period, money(figure), rate_shown, money(base),
                                                                                         money(expected), money(gap))})
    return _result(entry, model, rows, not_checked, terms, {'left_is': name_of(s['figure']), 'right_is': 'rate x base'})


def at_most_share_of_base(entry: dict, model: Model) -> dict:
    """figure <= share x base, the base floored at zero; without a share, figure <= base."""
    s = entry['settings']
    rows, not_checked = [], []
    for i in model.scope(s.get('scope', 'all')):
        period = model.labels[i]
        try:
            figure = sum((a for _n, a in model.terms(s['figure'], i)), Decimal(0))
            base = sum((a for _n, a in model.terms(s['base'], i)), Decimal(0))
            share = model.value(s['share'], i) if s.get('share') else Decimal(1)
        except Missing as missing:
            why = str(missing)
            if s.get('share') and name_of(s['share']) in why:
                why = 'no limit is stated in the file (%s)' % name_of(s['share'])
            not_checked.append({'period': period, 'why': why})
            continue
        limit = share * max(base, Decimal(0))
        over = figure - limit
        how = '%s of %s' % (percent(share), money(base)) if s.get('share') else 'the balance available'
        rows.append({'period': period, 'left': plain(figure), 'right': plain(limit), 'over': plain(over), 'share': plain(share), 'base': plain(base),
                     'holds': 'yes' if over <= model.tolerance else 'no', 'shown': '%s %s against a limit of %s (%s)' % (period, money(figure), money(limit), how),
                     'finding': '%s: %s is %s, the limit is %s (%s), over by %s' % (period, name_of(s['figure']), money(figure), money(limit), how, money(over))})
    return _result(entry, model, rows, not_checked, [], {})


def zero_unless(entry: dict, model: Model) -> dict:
    """The figure is zero unless the driver is negative (or positive)."""
    s = entry['settings']
    rows, not_checked = [], []
    for i in model.scope(s.get('scope', 'all')):
        period = model.labels[i]
        try:
            figure = sum((a for _n, a in model.terms(s['figure'], i)), Decimal(0))
            driver = sum((a for _n, a in model.terms(s['driver'], i)), Decimal(0))
        except Missing as missing:
            not_checked.append({'period': period, 'why': str(missing)})
            continue
        allowed = driver < 0 if s['driver_is'] == 'negative' else driver > 0
        rows.append({'period': period, 'figure': plain(figure), 'driver': plain(driver), 'holds': 'yes' if allowed or abs(figure) <= model.tolerance else 'no',
                     'finding': '%s: %s is %s while %s is %s' % (period, name_of(s['figure']), money(figure), side_name(s['driver']), money(driver))})
    return _result(entry, model, rows, not_checked, [], {})


def sign_of_figure(entry: dict, model: Model) -> dict:
    s = entry['settings']
    rows, not_checked = [], []
    for ref in s['figures'].split():
        for i in model.scope(s.get('scope', 'all')):
            period = model.labels[i]
            try:
                figure = model.value(ref, i)
            except Missing as missing:
                not_checked.append({'period': period, 'why': str(missing)})
                continue
            good = figure >= 0 if s['sign'] == 'not negative' else figure <= 0
            rows.append({'period': period, 'figure_name': name_of(ref), 'amount': plain(figure), 'holds': 'yes' if good else 'no',
                         'finding': '%s: %s is %s' % (period, name_of(ref), money(figure))})
    return _result(entry, model, rows, not_checked, [], {'sign': s['sign']})


def sign_follows_change(entry: dict, model: Model) -> dict:
    """A flow has the opposite (or the same) sign as the change in a balance; no change, no flow."""
    s = entry['settings']
    rows, not_checked = [], []
    for i in model.scope('from_second'):
        period = model.labels[i]
        try:
            figure, change = model.value(s['figure'], i), model.value(s['balance'], i) - model.value(s['balance'], i - 1)
        except Missing as missing:
            not_checked.append({'period': period, 'why': str(missing)})
            continue
        sign = lambda x: (x > 0) - (x < 0)
        good = sign(figure) == (-sign(change) if s['relation'] == 'opposite' else sign(change))
        rows.append({'period': period, 'figure': plain(figure), 'change': plain(change), 'holds': 'yes' if good else 'no',
                     'finding': '%s: %s is %s while %s moved by %s' % (period, name_of(s['figure']), money(figure), name_of(s['balance']), money(change))})
    return _result(entry, model, rows, not_checked, [], {})


def ratio_in_range(entry: dict, model: Model) -> dict:
    """numerator / denominator (x a factor) inside the low and high the file states. No range stated: not checked."""
    s = entry['settings']
    rows, not_checked, warned = [], [], []
    for i in model.scope(s.get('scope', 'all')):
        period = model.labels[i]
        bounds = {}
        for side in ('low', 'high', 'warn'):
            if s.get(side):
                try:
                    bounds[side] = model.value(s[side], i)
                except Missing:
                    pass
        if 'low' not in bounds and 'high' not in bounds:
            not_checked.append({'period': period, 'why': 'no range stated in the file (%s)' % name_of(s.get('low') or s.get('high'))})
            continue
        try:
            num = sum((a for _n, a in model.terms(s['num'], i)), Decimal(0))
            den = sum((a for _n, a in model.terms(s['den'], i)), Decimal(0))
            times = model.value(s['times'], i) if s.get('times') else Decimal(1)
        except Missing as missing:
            not_checked.append({'period': period, 'why': str(missing)})
            continue
        if den == 0 or (s.get('den_positive') and den < 0):
            not_checked.append({'period': period, 'why': 'the denominator, %s, is %s' % (side_name(s['den']), 'zero' if den == 0 else 'negative')})
            continue
        value = (num / den * times).quantize(Decimal('0.000001'))
        shown = percent(value.quantize(Decimal('0.0001'))) if s.get('unit') == 'percent' else ratio_text(value, 2)
        show = (lambda x: percent(x)) if s.get('unit') == 'percent' else plain
        good = ('low' not in bounds or value >= bounds['low']) and ('high' not in bounds or value <= bounds['high'])
        band = 'red' if not good else 'green'
        if good and 'warn' in bounds and ((('high' in bounds) and value > bounds['warn']) or (('low' in bounds) and 'high' not in bounds and value < bounds['warn'])):
            band = 'yellow'
            warned.append('%s %s (warning from %s)' % (period, shown, show(bounds['warn'])))
        limits = ' to '.join(show(bounds[side]) for side in ('low', 'high') if side in bounds)
        limits = ('%s' % limits) if len(bounds.keys() & {'low', 'high'}) == 2 else ('at least ' if 'low' in bounds else 'at most ') + limits
        rows.append({'period': period, 'value': plain(value), 'numerator': plain(num), 'denominator': plain(den), 'band': band,
                     'low': plain(bounds['low']) if 'low' in bounds else '', 'high': plain(bounds['high']) if 'high' in bounds else '',
                     'warn': plain(bounds['warn']) if 'warn' in bounds else '', 'holds': 'yes' if good else 'no', 'shown': '%s %s' % (period, shown),
                     'finding': '%s: %s, stated %s (RED)' % (period, shown, limits), 'limits': limits})
    facts = {'warning': '; '.join(warned)} if warned else {}
    out = _result(entry, model, rows, not_checked, [], facts)
    if out['status'] == 'holds':
        out['line'] = out['line'].replace('. Checked in', ' (%s). Checked in' % rows[0]['limits'], 1)
    return out


def ordered_across_scenarios(entry: dict, model: Model) -> dict:
    """upside > base > downside (or the reverse), strictly, in every projected period. The base is worked out from
    the statements; the upside and the downside are the summary figures the file states."""
    s = entry['settings']
    rows, not_checked = [], []
    for i in model.scope('projected'):
        period = model.labels[i]
        try:
            values = {}
            for scenario in ('upside', 'base', 'downside'):
                if scenario == 'base':
                    num = sum((a for _n, a in model.terms(s['base_num'], i)), Decimal(0))
                    den = sum((a for _n, a in model.terms(s['base_den'], i)), Decimal(0)) if s['den'] else None
                else:
                    num = model.value('scn.%s.%s' % (scenario, s['num']), i)
                    den = model.value('scn.%s.%s' % (scenario, s['den']), i) if s['den'] else None
                if den is not None and den <= 0:
                    raise Missing('%s is not positive in the %s case, so the ratio says nothing' % (s['den'].replace('_', ' '), scenario))
                values[scenario] = num if den is None else (num / den).quantize(Decimal('0.000001'))
        except Missing as missing:
            not_checked.append({'period': period, 'why': str(missing)})
            continue
        up, base, down = values['upside'], values['base'], values['downside']
        good = up > base > down if s['order'] == 'upside highest' else up < base < down
        show = money if not s['den'] else (lambda x: ratio_text(x, 4))
        sign = '>' if s['order'] == 'upside highest' else '<'
        text = '%s upside %s, base %s, downside %s' % (period, show(up), show(base), show(down))
        rows.append({'period': period, 'upside': plain(up), 'base': plain(base), 'downside': plain(down), 'holds': 'yes' if good else 'no',
                     'shown': text, 'finding': text + ' (wanted upside %s base %s downside)' % (sign, sign)})
    return _result(entry, model, rows, not_checked, [], {'order': s['order']})


def labels_agree(entry: dict, model: Model) -> dict:
    """Every block states the same label (currency, units) as the file."""
    field = entry['settings']['field']
    blocks = model.m.get('blocks') or {}
    want = (blocks.get('the file') or {}).get(field)
    if not isinstance(want, str) or not want.strip():
        return _result(entry, model, [], [{'period': 'the file', 'why': 'the file does not state its ' + field}], [], {})
    rows, not_checked = [], []
    for name, block in blocks.items():
        if name == 'the file':
            continue
        stated = block.get(field)
        if not isinstance(stated, str) or not stated.strip():
            not_checked.append({'period': name, 'why': '%s does not state its %s' % (name, field)})
            continue
        rows.append({'period': name, 'stated': stated, 'wanted': want, 'holds': 'yes' if stated.strip().lower() == want.strip().lower() else 'no',
                     'finding': '%s states %s where the file states %s' % (name, json.dumps(stated), json.dumps(want))})
    return _result(entry, model, rows, not_checked, [], {'label': want})


def label_stated(entry: dict, model: Model) -> dict:
    block, _dot, field = entry['settings']['label'].partition('.')
    stated = (model.rest.get(block) or {}).get(field)
    if not isinstance(stated, str) or not stated.strip():
        return _result(entry, model, [], [{'period': 'the ' + block, 'why': 'the %s do not name the %s' % (block, field)}], [], {})
    return _result(entry, model, [{'period': 'the ' + block, 'stated': stated, 'holds': 'yes', 'shown': stated, 'finding': ''}], [], [], {'label': stated})


PARTS = {'two_figures_tie': two_figures_tie, 'parts_add_up': parts_add_up, 'roll_forward': roll_forward, 'opening_is_prior_closing': opening_is_prior_closing,
         'figure_is_rate_times_base': figure_is_rate_times_base, 'at_most_share_of_base': at_most_share_of_base, 'zero_unless': zero_unless,
         'sign_of_figure': sign_of_figure, 'sign_follows_change': sign_follows_change, 'ratio_in_range': ratio_in_range,
         'ordered_across_scenarios': ordered_across_scenarios, 'labels_agree': labels_agree, 'label_stated': label_stated}


def run_rule(rule_id: str, model: object) -> dict:
    """One rule, one room."""
    entry = RULE_BY_ID[rule_id]
    if not isinstance(model, dict) or model.get('ran') != 'yes':
        line = 'NOT CHECKED: %s: the starter file is not usable.' % entry['title']
        return {'rule': rule_id, 'category': entry['category'], 'part': entry['part'], 'title': entry['title'], 'status': 'not checked',
                'reason': 'the starter file is not usable', 'evaluated': 'no', 'checked': 0, 'failed': 0, 'unchecked': 1, 'held_count': 0,
                'other_reasons': 0, 'tolerance': '0',
                'periods': [], 'not_checked': [{'period': 'the file', 'why': 'the starter file is not usable'}], 'terms': [], 'difference_sum': '0',
                'fallbacks': [], 'line': line}
    return PARTS[entry['part']](entry, Model(model))


# ---- collect, master, figures -----------------------------------------------------------------------------------

def bare_figures(result: dict) -> dict:
    """A rule's result without any sentence in it: the figures and counts only."""
    words = ('shown', 'finding', 'limits', 'why', 'period', 'name', 'figure_name')
    keep = {key: value for key, value in result.items() if key in ('checked', 'failed', 'unchecked', 'held_count', 'other_reasons', 'tolerance', 'difference_sum')}
    keep['periods'] = [{key: value for key, value in row.items() if key not in words} for row in result.get('periods') or []]
    keep['terms'] = [{key: value for key, value in row.items() if key not in words} for row in result.get('terms') or []]
    return keep


def collect_category(code: str, results: list) -> dict:
    """The rules of one category, each with its one line; and no figure in a line without a source in that rule's own rows."""
    wanted = [entry['id'] for entry in RULES if entry['category'] == code]
    rows, unsourced, missing = [], [], []
    for rule_id, result in zip(wanted, results):
        if not isinstance(result, dict) or result.get('rule') != rule_id or result.get('status') not in ('holds', 'does not hold', 'not checked'):
            missing.append(rule_id)
            continue
        sources = [bare_figures(result)]
        for number in unsourced_numbers(result['line'], sources):
            unsourced.append({'rule': rule_id, 'number': number})
        rows.append({'rule': rule_id, 'status': result['status'], 'line': result['line'], 'checked': result['checked'], 'failed': result['failed'],
                     'unchecked': result['unchecked'], 'fallbacks': result.get('fallbacks') or []})
    return {'category': code, 'rules': rows, 'count': len(rows), 'expected': len(wanted), 'missing': missing, 'unsourced': unsourced}


def union(categories: list) -> dict:
    rows = [row for category in categories for row in (category or {}).get('rules') or []]
    return {'rules': rows, 'count': len(rows), 'categories': [category.get('category') for category in categories if isinstance(category, dict)]}


def master(half_a: object, half_b: object) -> dict:
    """The master check, computed: "all checks hold" only when no rule fails AND none is unchecked."""
    rows = list((half_a or {}).get('rules') or []) + list((half_b or {}).get('rules') or [])
    by_category = []
    for code, _prefix, title, _where in CATEGORIES:
        mine = [row for row in rows if row['rule'].split('-', 1)[0] == code]
        by_category.append({'category': code, 'title': title, 'rules': len(mine), 'hold': sum(1 for row in mine if row['status'] == 'holds'),
                            'do_not_hold': sum(1 for row in mine if row['status'] == 'does not hold'),
                            'not_checked': sum(1 for row in mine if row['status'] == 'not checked')})
    count = lambda status: sum(1 for row in rows if row['status'] == status)
    complete = [row['rule'] for row in rows] == [entry['id'] for entry in RULES]
    all_hold = complete and count('holds') == len(RULES)
    fallbacks = []
    for row in rows:
        for note in row.get('fallbacks') or []:
            if note not in fallbacks:
                fallbacks.append(note)
    return {'all_checks_hold': 'yes' if all_hold else 'no', 'complete': 'yes' if complete else 'no', 'rules': len(rows), 'rules_expected': len(RULES),
            'counts': [{'status': status, 'n': count(status)} for status in ('holds', 'does not hold', 'not checked')], 'by_category': by_category,
            'held': [row['rule'] for row in rows if row['status'] == 'holds'], 'failing': [row['rule'] for row in rows if row['status'] == 'does not hold'],
            'unchecked': [row['rule'] for row in rows if row['status'] == 'not checked'], 'fallbacks': fallbacks}


def master_view(mastered: object) -> dict:
    """The master check as its readers use it: the three counts are read from the list the engine's lock adds up, and
    "all checks hold" is worked out from them again."""
    m = mastered if isinstance(mastered, dict) else {}
    counts = {row.get('status'): row.get('n') for row in m.get('counts') or [] if isinstance(row, dict)}
    view = {'rules': m.get('rules', 0), 'hold': counts.get('holds', 0), 'do_not_hold': counts.get('does not hold', 0),
            'not_checked': counts.get('not checked', 0), 'complete': m.get('complete', 'no'), 'held': m.get('held') or [], 'failing': m.get('failing') or [],
            'unchecked': m.get('unchecked') or [], 'fallbacks': m.get('fallbacks') or []}
    view['all_checks_hold'] = 'yes' if view['complete'] == 'yes' and view['hold'] == view['rules'] == len(RULES) and m.get('all_checks_hold') == 'yes' else 'no'
    return view


def fig_category(code: str, category: object) -> str:
    prefix = next(prefix for c, prefix, _title, _where in CATEGORIES if c == code)
    return labelled(prefix, [row['line'] for row in (category or {}).get('rules') or []]) or '%s01: NOT CHECKED: no rule of this category was collected.\n' % prefix


def fig_master(mastered: object, model: object) -> str:
    m = master_view(mastered)
    if m.get('all_checks_hold') == 'yes':
        text = 'ALL CHECKS HOLD: %d of %d rules hold in the figures given.' % (m['hold'], m['rules'])
    else:
        text = 'NOT ALL CHECKS HOLD: of %d rules, %d hold, %d do not hold and %d were not checked.' % (
            m.get('rules', 0), m.get('hold', 0), m.get('do_not_hold', 0), m.get('not_checked', 0))
    lines = [text]
    if isinstance(model, dict) and model.get('ran') == 'yes':
        periods = model['periods']
        lines.append('%s. Figures in %s, %s. %d periods, %s to %s. Two figures agree when they differ by no more than %s.'
                     % (model['company'] or 'Company not named', model['currency'] or 'a currency the file does not state',
                        model['units'] or 'units the file does not state', len(periods), periods[0]['label'], periods[-1]['label'], money(dec(model['tolerance']))))
    return labelled('MA', lines)


def fig_known(input_check: object, model: object, picks: object, mastered: object) -> str:
    """LN what became of each line without a key; KP input problems; KD doubts about this file; KM what this check is."""
    lines, problems, doubts = [], [], []
    ran = isinstance(model, dict) and model.get('ran') == 'yes'
    for row in (model.get('lines') or []) if ran else []:
        name = '"%s" of the %s' % (row['label'], STATEMENTS[row['statement']])
        if row['fate'] == 'confirmed pick':
            lines.append('The line %s has no key in the file. A model read it as "%s" and the arithmetic confirmed it: %s.'
                         % (name, row['key'].replace('_', ' '), row['why']))
        elif row['fate'] == 'unconfirmed pick':
            lines.append('NOT RESOLVED: the line %s has no key in the file. A model read it as "%s" but that was not confirmed: %s. Rules that need it are not checked.'
                         % (name, row['picked'].replace('_', ' '), row['why']))
        elif row['fate'] in ('no pick', 'not asked'):
            lines.append('NOT RESOLVED: the line %s has no key in the file and %s. It is in no rule.' % (name, row['why']))
    for entry in (input_check or {}).get('problems') or []:
        problems.append('Input problem, %s: %s.' % (entry['where'], entry['detail'].rstrip('.')))
    if ran:
        rest = model.get('rest') or {}
        asm = rest.get('assumptions') or {}
        for note in (mastered or {}).get('fallbacks') or []:
            doubts.append('In this file %s.' % note)
        limit = asm.get('nol_limit_pct')
        if isinstance(limit, str) and limit and dec(limit) != Decimal('0.8'):
            doubts.append('The file states a loss deduction limit of %s; the United States federal figure this level read on irs.gov is 80%%. The file\'s figure was used.'
                          % percent(dec(limit)))
        if asm.get('stock_comp_credited_to') == 'apic':
            doubts.append('This file credits share-based pay to paid-in capital, so it is left out of the retained earnings rule and added to the equity rule. '
                          'The skill\'s core linkage adds it to retained earnings.')
        dta = ((rest.get('schedules') or {}).get('nol') or {}).get('deferred_tax_asset')
        if isinstance(dta, list) and any(isinstance(v, str) and dec(v) != 0 for v in dta):
            doubts.append('This file carries a deferred tax asset. Booking one needs a tax benefit in the income statement in the loss year, '
                          'which the rule "tax expense is zero when taxable income is zero or less" does not allow; the two rules can only both hold when the asset is nil.')
    notes = [
        'This is a check of figures, rule by rule. It says which rules hold in the figures given. It does not say the model is correct, and it cannot see '
        'formulas, colours, named ranges or anything else of a workbook.',
        'Nothing was corrected, plugged or rounded away. A rule that could not be worked out is "not checked", which counts as a failure of the master check.',
        'Rules that need the period before (changes in a balance) are checked from the second period on; the schedules carry their own opening balances, '
        'so their roll-forwards are checked in every period.',
        'Loss carryforward limit: the skill says "utilization at most 80% of EBT (post-2017 federal limitation)". The IRS Instructions for Form 1120 (2025), '
        'line 30, put it this way: losses arising in tax years beginning after 2017 can offset at most 80% of taxable income figured without the loss deduction '
        '(and without the section 199A and section 250 deductions), after any losses from before 2018, which are not limited. Other IRS material says the limit '
        'applies to tax years beginning after 2020. EBT is a book figure, not taxable income, so the skill\'s wording is inexact. This level takes the percentage '
        'from the file and uses taxable income before the deduction where the loss schedule states it. United States federal only; not tax advice.',
        'The skill states the retained earnings rule twice, once with share-based pay added and once without. This level follows what the file says about '
        'where share-based pay is credited.',
        'The scenario rules compare the upside and downside summary figures stated in the file with a base worked out from the statements. Free cash flow is '
        'cash from operations less capital spending.',
    ]
    return (labelled('LN', lines) or 'LN01: Every usable line of the statements has a stated key; no model was asked anything.\n') \
        + labelled('KP', problems) + labelled('KD', doubts) + labelled('KM', notes)


def figures_sheet(parts: list) -> str:
    sheet = ''.join(part if part.endswith('\n') or not part else part + '\n' for part in parts)
    labels = [label for label, _text in read_labelled(sheet)]
    if len(set(labels)) != len(labels):
        raise ValueError('a label is used twice on the figures sheet')
    return sheet


def figures_gate(sheet: str, half_a: object, half_b: object, mastered: object, model: object, input_check: object, picks: object) -> dict:
    """One line per rule, in order, and it is the line the rule's room wrote; every other number on the sheet is a
    number of the master check, the model, the input check or a fixed sentence of this level."""
    rows = list((half_a or {}).get('rules') or []) + list((half_b or {}).get('rules') or [])
    on_sheet = dict(read_labelled(sheet))
    wrong, unsourced = [], []
    for code, prefix, _title, _where in CATEGORIES:
        mine = [row for row in rows if row['rule'].split('-', 1)[0] == code]
        lines = [text for label, text in on_sheet.items() if re.fullmatch(prefix + r'\d+', label)]
        if mine and lines != [row['line'] for row in mine]:
            wrong.append('the %s lines of the sheet are not the lines of the rules, each once, in order' % prefix)
        if len(mine) != sum(1 for entry in RULES if entry['category'] == code):
            wrong.append('category %s does not hold every one of its rules' % code)
    sources = [mastered, input_check, picks, FIXED_NUMBERS,
               {key: value for key, value in (model or {}).items() if key in ('periods', 'tolerance', 'lines', 'company')},
               ((model or {}).get('rest') or {}).get('assumptions')]
    checked = 0
    for label, text in on_sheet.items():
        if label[:2] in ('MA', 'LN', 'KP', 'KD', 'KM'):
            checked += len(number_tokens(text))
            unsourced += [{'line': label, 'number': number} for number in unsourced_numbers(text, sources)]
    return {'ok': not wrong and not unsourced, 'wrong': wrong, 'unsourced': unsourced, 'rule_lines': len(rows), 'numbers_checked': checked, 'lines': len(on_sheet)}


# ---- the report -------------------------------------------------------------------------------------------------

def _take(store: object, prefix: str) -> list:
    return [text for label, text in store_pieces(store).items() if re.fullmatch(prefix + r'\d+', label)]


def _bullets(texts: list) -> str:
    return ''.join('- %s\n' % text for text in texts)


def report_checks(store: object) -> str:
    text = '## Master check\n\n' + _bullets(_take(store, 'MA'))
    for _code, prefix, title, _where in CATEGORIES:
        text += '\n## %s\n\n%s' % (title, _bullets(_take(store, prefix)))
    return text


def report_known(store: object) -> str:
    rule_lines = [line for _code, prefix, _title, _where in CATEGORIES for line in _take(store, prefix)]
    text = '## Known failures and doubts\n'
    for title, lines in (('Rules that do not hold', [line for line in rule_lines if line.startswith('DOES NOT HOLD:')]),
                         ('Rules that were not checked', [line for line in rule_lines if line.startswith('NOT CHECKED:')]),
                         ('Statement lines without a stated key', _take(store, 'LN')), ('Problems in the starter file', _take(store, 'KP')),
                         ('Doubts about this file', _take(store, 'KD')), ('What this check is, and is not', _take(store, 'KM'))):
        text += '\n### %s\n\n%s' % (title, _bullets(lines) if lines else 'None.\n')
    return text


def report_join(checks: str, known: str) -> str:
    head = ('# Three-statement tie-out\n\nEvery line that starts with "- " is a line of the figures sheet, pasted whole. '
            'It says which rules hold in the figures given; it does not say the model is correct.\n')
    return '\n'.join(part.rstrip('\n') + '\n' for part in (head, checks, known))


def report_quoted(report: str, store: object) -> dict:
    lines = quoted(after('- ', report), store)
    return {'figures': lines, 'quotes': len(lines)}


def report_gate(report: str, store: object) -> dict:
    """The report is the sheet and nothing else: no digit outside a pasted line; every line of the sheet is in it;
    every rule that does not hold or was not checked, every unresolved line, problem and doubt is under the known failures."""
    pieces = store_pieces(store)
    wrong = []
    pasted = after('- ', report)
    outside = [line for line in report.split('\n') if not line.startswith('- ')]
    with_digit = [line for line in outside if re.search(r'\d', line)]
    if with_digit:
        wrong.append('a figure stands outside a pasted line: ' + with_digit[0][:80])
    if [line for line in pasted if line not in set(pieces.values())]:
        wrong.append('a line marked as pasted is not a line of the figures sheet')
    left_out = [label for label, text in pieces.items() if text not in pasted]
    if left_out:
        wrong.append('lines of the figures sheet are not in the report: ' + ', '.join(left_out[:12]))
    tail = report[report.find('## Known failures and doubts'):] if '## Known failures and doubts' in report else ''
    known = 0
    for label, text in pieces.items():
        if label[:2] in ('LN', 'KP', 'KD', 'KM') or text.startswith(('DOES NOT HOLD:', 'NOT CHECKED:')):
            known += 1
            if '- ' + text + '\n' not in tail:
                wrong.append('%s is not under the known failures' % label)
    return {'ok': not wrong, 'wrong': wrong, 'figure_lines_pasted': len(pasted), 'sheet_lines': len(pieces), 'lines_under_known_failures': known}


def quotes_gate(files: dict) -> dict:
    total, wrong = 0, []
    for name, data in files.items():
        if not isinstance(data, dict):
            wrong.append(name + ' was not read')
            continue
        for key in ('picks', 'figures'):
            for pick in data.get(key) or []:
                total += 1
                if not isinstance(pick, dict) or str(pick.get('id', '')).startswith('NOT-IN-STORE'):
                    wrong.append('%s holds a quote that is in no store' % name)
    return {'ok': not wrong, 'wrong': wrong, 'quotes': total, 'files': len(files)}


def receipt(report: str, input_check: object, model: object, model_check: object, mastered: object, figures_check: object, report_check: object,
            quotes_check: object) -> dict:
    """`ready` is computed from the gates: the report can be relied on as a record of what was checked. It never says
    the model is correct: it says which rules held, which did not, and which could not be checked."""
    def ok(value: object) -> bool:
        return isinstance(value, dict) and value.get('ok') is True
    m = master_view(mastered)
    ran = isinstance(model, dict) and model.get('ran') == 'yes'
    gates = {'model': ok(model_check), 'figures': ok(figures_check), 'report': ok(report_check), 'quotes': ok(quotes_check),
             'every_rule_reported': m.get('complete') == 'yes'}
    unresolved = len(model.get('unresolved') or []) if ran else 0
    known = {'rules_that_do_not_hold': m.get('do_not_hold', 0), 'rules_not_checked': m.get('not_checked', 0), 'lines_not_resolved': unresolved,
             'input_problems': (input_check or {}).get('problem_count', 0), 'figures_used_in_place_of_a_missing_one': len(m.get('fallbacks') or []),
             'file_not_usable': 0 if ran else 1}
    return {'ready': all(gates.values()), 'gates': gates, 'says_the_model_is_correct': False, 'all_checks_hold': m.get('all_checks_hold', 'no'),
            'rules': m.get('rules', 0), 'rules_that_hold': m.get('hold', 0), 'rules_that_do_not_hold': m.get('do_not_hold', 0),
            'rules_not_checked': m.get('not_checked', 0), 'held': m.get('held') or [], 'failing': m.get('failing') or [], 'unchecked': m.get('unchecked') or [],
            'quotes_held_to_a_store': (quotes_check or {}).get('quotes', 0), 'known_failures': known, 'known_failure_count': sum(known.values()),
            'word_count': len(report.split()),
            'summary': 'Three-statement tie-out: %d of %d rules hold, %d do not hold, %d were not checked.'
                       % (m.get('hold', 0), m.get('rules', 0), m.get('do_not_hold', 0), m.get('not_checked', 0))}


# ---- dispatch ------------------------------------------------------------------------------------------------

STARTER = 'in/three-statement-model.json'


def rule_file(rule_id: str) -> str:
    return 'out/rule-%s.json' % rule_id


def run(station: str, root) -> str:
    root = Path(root)
    station = station or ''

    def text(path: str) -> str:
        return (root / path).read_text(encoding='utf-8')

    def raw(path: str) -> bytes:
        return (root / path).read_bytes()

    def data(path: str) -> object:
        try:
            return json.loads(text(path))
        except ValueError:
            return None

    def dump(value: dict) -> str:
        return json.dumps(value, indent=1, ensure_ascii=False) + '\n'

    def numbered(pattern: str) -> list:
        return [pattern % number for number in range(1, LINE_SLOTS + 1)]

    if station == 'ts-check-input':
        return dump(check_input(raw(STARTER)))
    if station == 'ts-labels':
        return label_lines(raw(STARTER))
    if station == 'ts-labels-store':
        return make_store(raw('out/labels.md'), read_labelled(text('out/labels.md')), 'out/labels.md')
    if station == 'ts-canon':
        return canon_lines(raw(STARTER))
    if station == 'ts-canon-store':
        return make_store(raw('out/canon.md'), read_labelled(text('out/canon.md')), 'out/canon.md')
    if re.fullmatch(r'ts-line-slot-\d\d', station):
        return line_slot(int(station[-2:]), data('out/labels-store.json'), data('out/canon-store.json'))
    if station == 'ts-line-slots-quoted':
        return dump(slots_quoted([text(path) for path in numbered('out/line-slot-%02d.md')], data('out/labels-store.json')))
    if station == 'ts-picks':
        return dump(collect_picks(data('out/labels-store.json'), data('out/canon-store.json'), [data(path) for path in numbered('out/line-pick-%02d.json')]))
    if station == 'ts-model':
        return dump(build_model(raw(STARTER), data('out/input-check.json'), data('out/picks.json')))
    if station == 'ts-model-gate':
        return dump(model_gate(raw(STARTER), data('out/picks.json'), data('out/model.json')))
    if station.startswith('ts-rule-') and station[8:] in RULE_BY_ID:
        return dump(run_rule(station[8:], data('out/model.json')))
    if station.startswith('ts-collect-') and station[11:] in CAT_CODES:
        code = station[11:]
        return dump(collect_category(code, [data(rule_file(entry['id'])) for entry in RULES if entry['category'] == code]))
    if station in ('ts-rules-a', 'ts-rules-b'):
        return dump(union([data('out/cat-%s.json' % code) for code in (HALF_A if station.endswith('a') else HALF_B)]))
    if station == 'ts-master':
        return dump(master(data('out/rules-a.json'), data('out/rules-b.json')))
    if station.startswith('ts-fig-') and station[7:] in CAT_CODES:
        return fig_category(station[7:], data('out/cat-%s.json' % station[7:]))
    if station == 'ts-fig-master':
        return fig_master(data('out/master.json'), data('out/model.json'))
    if station == 'ts-fig-known':
        return fig_known(data('out/input-check.json'), data('out/model.json'), data('out/picks.json'), data('out/master.json'))
    if station == 'ts-figures-a':
        return figures_sheet([text('out/fig-master.md')] + [text('out/fig-%s.md' % code) for code in HALF_A])
    if station == 'ts-figures-b':
        return figures_sheet([text('out/fig-%s.md' % code) for code in HALF_B] + [text('out/fig-known.md')])
    if station == 'ts-figures-sheet':
        return figures_sheet([text('out/figures-a.md'), text('out/figures-b.md')])
    if station == 'ts-figures-store':
        return make_store(raw('out/figures.md'), read_labelled(text('out/figures.md')), 'out/figures.md')
    if station == 'ts-figures-quoted':
        picks = [{'id': label, 'text': line} for label, line in read_labelled(text('out/figures.md'))]
        return dump({'picks': picks, 'quotes': len(picks)})
    if station == 'ts-figures-gate':
        return dump(figures_gate(text('out/figures.md'), data('out/rules-a.json'), data('out/rules-b.json'), data('out/master.json'), data('out/model.json'),
                                 data('out/input-check.json'), data('out/picks.json')))
    if station == 'ts-report-checks':
        return report_checks(data('out/figures-store.json'))
    if station == 'ts-report-known':
        return report_known(data('out/figures-store.json'))
    if station == 'ts-report-join':
        return report_join(text('out/report-checks.md'), text('out/report-known.md'))
    if station == 'ts-report-quoted':
        return dump(report_quoted(text('out/report.md'), data('out/figures-store.json')))
    if station == 'ts-report-gate':
        return dump(report_gate(text('out/report.md'), data('out/figures-store.json')))
    if station == 'ts-quotes-gate':
        return dump(quotes_gate({name: data('out/%s.json' % name) for name in ('figures-quoted', 'line-slots-quoted', 'report-quoted')}))
    if station == 'ts-receipt':
        return dump(receipt(text('out/report.md'), data('out/input-check.json'), data('out/model.json'), data('out/model-check.json'), data('out/master.json'),
                            data('out/figures-check.json'), data('out/report-check.json'), data('out/quotes-check.json')))
    raise ValueError('Station contract mismatch')


def main() -> int:
    incoming = Path('/room/in')
    contract = json.loads((incoming / 'station/contract.json').read_bytes().decode('utf-8'))
    outputs = contract.get('outputs') or []
    if not isinstance(outputs, list) or len(outputs) != 1:
        raise ValueError('each step writes one file')
    wrote = run(contract.get('station_id'), incoming)
    out_file = Path('/room/out') / outputs[0]
    out_file.parent.mkdir(parents=True, exist_ok=True)
    out_file.write_text(wrote, encoding='utf-8')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())

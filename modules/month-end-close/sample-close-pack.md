# Close pack: Harbor Kiln Studio (made up), October 2026

Everything in this file is invented for testing. One file holds the whole pack; each part has its own heading.

## settings
period: 2026-10
as_of: 2026-10-31
source_label: bank
gl_balance: 27025.25
bank_balance: 22889.60
date_window_days: 5
tolerance: 0.005
escalate_days: 60
stale_days: 90
preparer: Mara
reviewer: Tobias
flux_pct: 10
flux_abs: 10000
flux_rule: and
flux_compare: prior
flux_reviewer: Tobias

## gl
date,amount,ref,description
2026-10-02,8400.00,INV-2041,Receipt Lakeview Cafe
2026-10-05,-2150.00,CHK-7101,Studio rent
2026-10-08,-3690.00,CHK-7102,Clay supplier Redfern
2026-10-12,1275.50,,Market stall takings
2026-10-20,-640.25,CHK-7104,Kiln repair
2026-10-29,-980.00,CHK-7107,Glaze order
2026-10-30,5120.00,DEP-1030,Deposit Orchard School
2026-07-08,-310.00,CHK-6990,Customer refund never cashed

## bank
date,amount,ref,description
2026-10-03,8400.00,INV-2041,LAKEVIEW CAFE TRANSFER
2026-10-06,-2150.00,7101,CHECK 7101
2026-10-09,-3960.00,7102,CHECK 7102
2026-10-13,1275.50,,CASH DEPOSIT
2026-10-22,-640.25,7104,CHECK 7104
2026-10-31,-42.00,,ACCOUNT SERVICE FEE
2026-10-31,6.35,,INTEREST CREDIT

## flux
account,name,current,prior,explanation,evidence,owner
4100,Studio sales,96400,81200,"Two wholesale orders shipped in October: Lakeview Cafe 9.8k and Orchard School 5.1k",Sales ledger October,Mara
5200,Clay and glaze,31800,19900,,,Ines
5400,Kiln energy,14900,3600,timing,,Ines
6100,Studio rent,25800,12900,Increase of 12.9k in line with the usual pattern for the season,Lease file,Tobias
6500,Market fees,23500,11000,Three extra market weekends in October at about 4.2k each,,Mara
2200,Customer deposits,-4200,6100,Deposits refunded,,Mara
6300,Repairs,1840,1200,,,Mara
6900,Bank charges,126,84,Higher charges,,Mara
1300,Prepaid insurance,2400,2400,,,Mara

## plan
{"period": "2026-10", "close_start": "2026-11-02", "target_wd": 4, "holidays": ["2026-11-03"],
 "tasks": [
  {"id": "sales-cutoff", "name": "Sales cut-off and invoicing", "owner": "Mara", "duration_days": 1, "depends_on": []},
  {"id": "purchases-cutoff", "name": "Purchase invoices and accruals", "owner": "Ines", "duration_days": 1, "depends_on": []},
  {"id": "stock-count", "name": "Clay and glaze stock count", "owner": "Ines", "duration_days": 1, "depends_on": []},
  {"id": "bank-rec", "name": "Bank reconciliation", "owner": "Mara", "reviewer": "Tobias", "duration_days": 0.5, "depends_on": ["sales-cutoff"], "key_control": true, "deadline_wd": 2},
  {"id": "accruals", "name": "Accruals and prepaids", "owner": "Ines", "reviewer": "Ines", "duration_days": 1, "depends_on": ["purchases-cutoff", "stock-count"], "key_control": true},
  {"id": "depreciation", "name": "Kiln depreciation", "owner": "", "duration_days": 0.5, "depends_on": ["purchases-cutoff"]},
  {"id": "trial-balance", "name": "Trial balance", "owner": "Mara", "duration_days": 1, "depends_on": ["bank-rec", "accruals", "depreciation"]},
  {"id": "flux", "name": "Flux review", "owner": "Tobias", "reviewer": "Owner", "duration_days": 1, "depends_on": ["trial-balance"], "key_control": true},
  {"id": "pack", "name": "Management pack", "owner": "Tobias", "duration_days": 1, "depends_on": ["flux"], "deadline_wd": 4}
 ]}

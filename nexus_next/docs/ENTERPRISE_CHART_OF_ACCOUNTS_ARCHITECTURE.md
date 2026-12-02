# Enterprise Chart of Accounts Architecture (AdmRail v2)

## Objective

Evolve the existing chart of accounts toward an Oracle-style segmented accounting structure while preserving the current ledger as the source of truth. This is an architectural direction, not a claim of Oracle certification or feature parity.

## Existing foundations (keep and extend)

- `ChartOfAccount`: company-scoped hierarchical natural accounts with parent, nature, group/detail, posting permission, and active status.
- `AccountRole`: maps operational posting roles to detail accounts, optionally scoped by company activity.
- `JournalEntry.branch`: branch segment at journal-header level.
- `JournalLine.cost_center`: current analytical segment at journal-line level.
- `CompanyActivity`: company activity context used by role mappings.
- Posted journal entries and their lines are immutable; historical account codes and balances must not be silently rewritten.

## Target accounting segments

| Segment | AdmRail source / target | Level | Purpose |
|---|---|---|---|
| Legal entity | Company | Journal/company scope | Separate legal books and balances |
| Branch | JournalEntry.branch | Header | Branch reporting and access control |
| Natural account | ChartOfAccount | Line | Asset, liability, equity, revenue, expense classification |
| Cost center | CostCenter | Line | Department, operating unit, responsibility center |
| Project | New analytical dimension value (planned) | Line | Project/job profitability |
| Activity | CompanyActivity | Company context initially | Activity-specific account templates and role mapping |
| Future segments | Configurable analytical dimensions | Line | Extend without encoding dimensions into account numbers |

The branch remains on the journal header because every line in the current journal belongs to that branch. It must not be duplicated on each line unless a future inter-branch journal design explicitly requires it.

## Functional requirements

1. Keep the natural-account hierarchy readable, unlimited in practical depth, searchable by code/name, filterable by nature/group/detail/status, and navigable by breadcrumb.
2. Group accounts never accept postings. Only active detail accounts with posting enabled can be used by journals or role mappings.
3. Keep account code unique within a company. Parent changes must reject cross-company links, cycles, non-group parents, and any operation that would make an account with posted history structurally ambiguous.
4. Separate account nature from analytical dimensions. Do not create a new natural account for every branch, department, employee, or project.
5. Configure analytical dimensions independently, with company-scoped code/name, hierarchy, active state, and validation of values against the journal's company.
6. Allow account-level dimension policies (optional / required / prohibited) only after all journal creation paths can enforce them consistently. Defaults for existing accounts must preserve current behavior.
7. Keep existing CostCenter values valid and preserve existing JournalLine.cost_center assignments during any future migration.
8. Dimension reporting must filter posted journal lines and reconcile exactly to the unfiltered general ledger. No dimension feature may change debit, credit, base-currency values, closing logic, or rollup totals.
9. Historical corrections use explicit reclassification journals / audit trail; never rewrite posted journal lines or account codes in place.
10. Account templates remain additive: they may add missing accounts and mappings, but may not rename, delete, re-parent, or change the nature of existing used accounts without an approved migration workflow.

## Delivery phases

### Phase A — Tree usability (current UI work)
- Search, filters, expand/collapse, group/detail distinction, account detail card, parent path, child count, posting state, and role mappings.
- No accounting data or schema changes.

### Phase B — Dimension foundation
- Add company-scoped generic analytical dimensions and hierarchical values.
- Provide API permissions and validation.
- Do not attach new dimensions to posted entries until journal serializer, manual journal UI, all source-document posting services, reversals, imports, and tests support them.

### Phase C — Journal-line integration
- Add optional dimension assignments to draft journal lines only.
- Validate company ownership, dimension/value compatibility, duplicate assignments, and account policies.
- Preserve old journal payload compatibility; omitted dimensions remain valid for existing accounts.
- Copy dimensions on reversals and source-generated entries where applicable.
- Enforce immutability after posting.

### Phase D — Reporting and reconciliation
- Add dimension filters and grouped reports.
- Compare each dimension report against direct aggregation of JournalLine for the same company, branch, date range, posting status, and closing-entry policy.
- Keep AccountPeriodBalance rollups unchanged until a separately tested dimension-aware rollup design is approved.
- Require exact debit/credit equality (no tolerance) against the direct ledger.

### Phase E — Migration and rollout
- Additive migrations only; existing records receive null/no-dimension defaults.
- Run migration checks and PostgreSQL tests before enabling the feature.
- Roll out by company behind an explicit feature flag; retain a direct-ledger fallback.
- Never enable dimension-based reporting for a company until reconciliation passes.

## Non-negotiable financial safety gates

- Work only on `admrail-v2`; never modify `main`.
- No update/delete/recode of posted journals, journal lines, or historical account codes.
- No change to existing account balances, journal totals, fiscal closing entries, or tax snapshots.
- Exact equality required between old and new totals for Trial Balance, General Ledger, Income Statement, Balance Sheet, and Cash Flow.
- Test partial-month boundaries, fiscal-year openings/closings, reversals, multiple branches, inactive accounts, and companies with no dimension assignments.
- A CI job still running is not a pass. Any failed or skipped required test must be reported explicitly.

## Current status

- Phase A UI improvements are committed on `admrail-v2`.
- Phases B–E are not yet implemented or approved by tests.
- This document does not authorize changing financial data or activating new dimensions in posting/reporting.

## Implementation audit — 2026-12-02

The following facts were re-checked against the current `admrail-v2` source:

- `JournalEntry.branch` is the current branch context; the journal-line model does not duplicate it.
- `JournalLine.cost_center` is the only analytical assignment currently present on journal lines in the accounting model inspected.
- `CostCenter` is company-scoped and hierarchical. Its serializer validates company ownership, and the journal-line serializer checks that a selected center belongs to the journal company.
- `JournalLine` also stores the transaction-currency snapshot; analytical dimensions must not be conflated with currency or alter base-currency debit/credit.
- No generic `AnalyticalDimension` / `DimensionValue` model or per-account dimension-policy model was found in the inspected accounting model, serializer, and API files.
- The existing cost-center reporting path groups by account, branch, and cost center. This is a useful precedent, not proof that every source-posting workflow supports future dimensions.

### Required source-path audit before Phase C

The integration audit must explicitly enumerate and test each writer of journal lines, not merely the manual journal endpoint:

1. Manual journal create/update and draft validation.
2. Sales invoices, receipts, credit notes, and sales returns.
3. Purchase invoices, supplier payments, debit notes, and purchase returns.
4. Inventory receipts, issues, adjustments, transfers, and inter-branch clearing.
5. Payroll, employee advances/loans, and payroll reversals.
6. Treasury, bank transactions, cheques, and bank reconciliation adjustments.
7. Fixed-asset acquisition, depreciation, disposal, and revaluation.
8. Accrual schedules, period-end adjustments, closing entries, and opening entries.
9. Imports, bulk operations, API integrations, and administrative correction flows.
10. Journal reversal and any source-document cancellation/reversal flow.

For each path, record whether it creates lines directly or delegates to a shared posting service, whether it can carry cost center today, how future dimensions would be copied, and which permissions/validation apply. A path is not considered covered until a test proves the persisted journal-line assignments.

### Safe next implementation boundary

Do not introduce a generic dimension schema or alter journal posting in this audit step. First complete the writer inventory and test-coverage map. Then implement a non-posting configuration foundation behind a feature flag, followed by draft-only line assignments. Posting remains blocked for accounts with required dimensions until every writer listed above enforces the same policy. Existing accounts default to the current behavior, and existing cost-center values remain untouched.

## Journal-line writer inventory — source scan on 2026-12-02

A source scan of the current `admrail-v2` branch found production journal-line creation in the following files. This is a writer inventory, not yet a proof that each workflow has complete dimension propagation; individual call sites and tests still need to be traced.

| Area | Production writer file(s) | Observed write pattern / audit note |
|---|---|---|
| Core accounting and reversals | `accounting/services.py`, `accounting/api.py` | Shared `post_journal` service; reversal path bulk-creates inverse lines. Verify dimension-copy behavior in any future extension. |
| Inventory posting and valuation | `inventory/posting.py`, `inventory/valuation.py` | Bulk-created posting lines; verify receipts/issues/adjustments/transfers all route through the expected service. |
| Sales and customer receipts | `sales/services.py`, `sales/return_services.py`, `sales/customer_refund_services.py`, `sales/receipt_batch_services.py` | Multiple invoice, receipt, return/refund, and batch posting paths create lines independently. |
| Purchasing and supplier settlement | `purchasing/services.py` | Multiple invoice, GRNI/accrual, allocation, payment, FX, and return posting call sites. |
| Treasury and bank/cash | `treasury/api.py`, `treasury/services.py` | API actions and service methods create journal lines; include bank statement adjustments and petty-cash/fund flows in detailed tracing. |
| Fixed assets | `assets/services.py` | Shared helper plus asset lifecycle postings; trace acquisition, depreciation, disposal, and payment paths. |
| HR / payroll | `hr/services.py` | Payroll posting helper creates each line directly and currently passes the employee's cost center. Future dimension propagation must preserve this source context. |
| FX subledger | `accounting/fx_subledger_services.py` | Revaluation postings create lines directly; determine whether dimensions should inherit from source invoice/subledger or remain unassigned by policy. |

### Cross-cutting observations

- Most operational modules create journal lines with `bulk_create`; payroll uses `objects.create` through a local helper. A future dimension feature cannot rely only on serializer validation because these services bypass the journal API serializer.
- The common `post_journal` service is a central validation boundary, but it runs after line creation. Required-dimension policy must be enforced before posting there as a final guard, while source workflows must also populate the intended values.
- Reversal creation is a separate path and must copy dimension assignments exactly from the original line when dimensions are introduced.
- The current accounting model's `JournalLine.cost_center` is not a generic dimension collection. Do not retrofit projects/departments into that field or overload its meaning.
- The inventory scan did not find a generic dimension model in the inspected accounting model/API/serializer. A similarly named analytic-dimension test path found by repository-wide search was not present at this branch path and is not evidence of an implementation in `admrail-v2`.

### Remaining audit work

For every writer above, trace the business entry point to its exact service function and add focused tests for: assignment propagation, cross-company rejection, inactive dimension/value rejection, required/prohibited policy, reversal copying, draft compatibility, and exact ledger reconciliation. Also inspect import/bulk-import code and any less common admin or migration utilities before enabling posting enforcement. Until this is complete, generic dimension integration remains blocked.

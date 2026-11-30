# AdmRail HR & Personnel Scope

## Product decision
The HR module uses one central employee record as the source of truth. Every HR operation references that employee record; separate workflows must not create duplicate employee identities.

**Explicit exclusion:** training, courses, competency development, and performance appraisal are out of scope and must not be added to the HR menu or implementation backlog unless the product owner changes this decision.

## Included workstreams

1. **Employee master file** — personal/contact data, family/dependants, national and insurance identifiers with encryption and permission-based masking, branch, department, position, manager, contract, salary reference, documents, and complete employment timeline.
2. **Organization and positions** — departments, sections, branches, job titles, reporting lines, headcount/position controls, and vacancy status.
3. **Recruitment and hiring** — manpower request, candidate file, interview stages and decisions, offer, hiring approval, contract creation, and conversion into the central employee record without duplicate data.
4. **Attendance and shifts** — work schedules, attendance, lateness, early departure, absence, permissions, overtime, Fridays and public holidays; keep future biometric integration possible without requiring hardware now.
5. **Leave and business trips** — independent leave and loan screens; leave types, balances, accrual/carry-forward rules, requests, approval, rejection, and mission/travel requests.
6. **Discipline and investigations** — complaints, investigation records, hearings, warnings, deductions, suspension, grievance, decisions, approvals, and immutable history.
7. **Payroll and compensation** — basic/insured wages, allowances, incentives, commissions, overtime, Friday work, loans/installments, tax and insurance rules by country and effective date, payroll review/approval/payment, and accounting posting.
8. **Insurance and benefits** — insurance eligibility, insurance number and wage, enrollment/change/withdrawal history, employer/employee shares, and company benefits.
9. **End of service** — resignation, retirement, termination, last working day, settlement, leave balance, outstanding loans, custody clearance, final payroll, and stopping future entitlements according to the approved reason/date.

## Cross-cutting rules

- Every employee-related record is company-scoped and checked against the employee's company and accessible branch.
- Confidential identifiers and document contents must be permission-controlled; do not expose them in broad list endpoints.
- Approved/posted payroll, disciplinary decisions, contracts, and employment-history events must not be silently overwritten or deleted. Use corrections or superseding records.
- Historical payroll and insurance/tax calculations retain the rule version used at the time; changing a rate must not recalculate closed periods.
- Leave requests, loans, attendance, contracts, and employee status changes remain separate workflows linked to the same employee.
- Resignation/retirement/termination must trigger controlled end-of-service checks; they must not erase employee history.
- Reports must cover headcount, organization, attendance, leave balances, payroll cost, insurance/tax, recruitment, discipline, turnover, and end-of-service.
- All UI labels and workflows are Arabic-first, with clear independent screens and consistent approval states.

## Delivery sequence

1. Employee file foundation and history (family, contracts, documents metadata, status timeline).
2. Organization and recruitment workflow.
3. Attendance, shifts, leave balances, and missions.
4. Discipline and investigations.
5. Payroll, insurance, country rules, and accounting integration.
6. End-of-service settlement and HR reports.
7. Full regression, tenant/branch permission tests, PostgreSQL migration checks, and Windows package validation.

This document defines the accepted scope; it does not claim that the listed capabilities are already implemented.

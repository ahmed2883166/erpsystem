from rest_framework.routers import DefaultRouter

from .api import (
    AttendanceViewSet, EndOfServiceRuleSetViewSet, EndOfServiceSettlementViewSet, EmployeeDisciplinaryActionViewSet, DepartmentViewSet, JobGradeViewSet, EmployeeComponentViewSet, EmployeeBonusRunViewSet, EmployeeFamilyMemberViewSet, EmployeeContractViewSet, EmployeeEmploymentEventViewSet,
    EmployeeBusinessTripViewSet, EmployeeLoanViewSet, EmployeeViewSet, JobPositionViewSet, LoanInstallmentViewSet,
    LeaveRequestViewSet, EmployeeLeaveBalanceViewSet, EmployeeSalaryHistoryViewSet, PayrollComponentViewSet, PayrollCycleViewSet,
    PayrollRuleSetViewSet, RecruitmentRequestViewSet, RecruitmentCandidateViewSet,
    RecruitmentInterviewViewSet, RecruitmentOfferViewSet, EmployeeInsuranceEventViewSet, EmployeeBenefitViewSet,
    SalaryIncreaseDecisionViewSet,
)

router = DefaultRouter()
router.register("departments", DepartmentViewSet, basename="hr-department")
router.register("positions", JobPositionViewSet, basename="hr-position")
router.register("job-grades", JobGradeViewSet, basename="hr-job-grade")
router.register("recruitment-requests", RecruitmentRequestViewSet, basename="hr-recruitment-request")
router.register("recruitment-candidates", RecruitmentCandidateViewSet, basename="hr-recruitment-candidate")
router.register("recruitment-interviews", RecruitmentInterviewViewSet, basename="hr-recruitment-interview")
router.register("recruitment-offers", RecruitmentOfferViewSet, basename="hr-recruitment-offer")
router.register("employees", EmployeeViewSet, basename="hr-employee")
router.register("end-of-service-rules", EndOfServiceRuleSetViewSet, basename="hr-end-of-service-rule")
router.register("end-of-service-settlements", EndOfServiceSettlementViewSet, basename="hr-end-of-service-settlement")
router.register("employee-family", EmployeeFamilyMemberViewSet, basename="hr-employee-family")
router.register("employee-contracts", EmployeeContractViewSet, basename="hr-employee-contract")
router.register("employment-events", EmployeeEmploymentEventViewSet, basename="hr-employment-event")
router.register("payroll-components", PayrollComponentViewSet, basename="payroll-component")
router.register("employee-components", EmployeeComponentViewSet, basename="employee-component")
router.register("bonus-runs", EmployeeBonusRunViewSet, basename="hr-bonus-run")
router.register("attendance", AttendanceViewSet, basename="hr-attendance")
router.register("disciplinary-actions", EmployeeDisciplinaryActionViewSet, basename="hr-disciplinary-action")
router.register("leave-requests", LeaveRequestViewSet, basename="hr-leave")
router.register("leave-balances", EmployeeLeaveBalanceViewSet, basename="hr-leave-balance")
router.register("business-trips", EmployeeBusinessTripViewSet, basename="hr-business-trip")
router.register("employee-loans", EmployeeLoanViewSet, basename="hr-loan")
router.register("loan-installments", LoanInstallmentViewSet, basename="hr-loan-installment")
router.register("salary-history", EmployeeSalaryHistoryViewSet, basename="hr-salary-history")
router.register("salary-increase-decisions", SalaryIncreaseDecisionViewSet, basename="hr-salary-increase-decision")
router.register("payroll-rule-sets", PayrollRuleSetViewSet, basename="payroll-rule-set")
router.register("payroll-cycles", PayrollCycleViewSet, basename="payroll-cycle")
router.register("insurance-events", EmployeeInsuranceEventViewSet, basename="hr-insurance-event")
router.register("employee-benefits", EmployeeBenefitViewSet, basename="hr-employee-benefit")

urlpatterns = router.urls

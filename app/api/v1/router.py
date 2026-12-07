from fastapi import APIRouter

from app.api.v1 import (
    accounts,
    ai,
    auth,
    billing,
    company_profile,
    health,
    hrms,
    inventory,
    loyalty,
    master_data,
    product_management,
    purchase_import,
    prescriptions,
    reports,
    transactions,
)

api_router = APIRouter()
api_router.include_router(health.router)
api_router.include_router(auth.router)
api_router.include_router(hrms.router)
api_router.include_router(master_data.router)
api_router.include_router(product_management.router)
api_router.include_router(billing.router)
api_router.include_router(loyalty.router)
api_router.include_router(company_profile.router)
api_router.include_router(transactions.router)
api_router.include_router(purchase_import.router)
api_router.include_router(accounts.router)
api_router.include_router(inventory.router)
api_router.include_router(prescriptions.doctors_router)
api_router.include_router(prescriptions.prescriptions_router)
api_router.include_router(ai.router)
api_router.include_router(reports.router)

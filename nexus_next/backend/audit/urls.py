from django.urls import path
from .api import AuditEventListView, DocumentAuditHistoryView

urlpatterns = [
    path("events/", AuditEventListView.as_view(), name="audit-events"),
    path("document-history/", DocumentAuditHistoryView.as_view(), name="audit-document-history"),
]

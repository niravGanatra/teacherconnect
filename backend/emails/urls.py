from django.urls import path
from .views import (
    OutreachMetricsView,
    SchoolClaimAssistView,
    SchoolClaimView,
    SesSnsWebhookView,
    UnsubscribeView,
)

urlpatterns = [
    path('claim/<str:token>/', SchoolClaimView.as_view(), name='school-claim'),
    path('claim/<str:token>/assist/', SchoolClaimAssistView.as_view(), name='school-claim-assist'),
    path('unsubscribe/', UnsubscribeView.as_view(), name='email-unsubscribe'),
    path('ses-webhook/', SesSnsWebhookView.as_view(), name='ses-sns-webhook'),
    path('admin/metrics/', OutreachMetricsView.as_view(), name='outreach-admin-metrics'),
]

from django.contrib import admin
from .models import (
    EmailSuppression,
    EmailVerificationStatus,
    OutreachCampaign,
    OutreachEvent,
    OutreachSendLog,
)


@admin.register(EmailSuppression)
class EmailSuppressionAdmin(admin.ModelAdmin):
    list_display = ('email', 'reason', 'source', 'created_at')
    list_filter = ('reason', 'source')
    search_fields = ('email', 'details')
    readonly_fields = ('created_at',)


@admin.register(EmailVerificationStatus)
class EmailVerificationStatusAdmin(admin.ModelAdmin):
    list_display = ('email', 'status', 'provider', 'checked_at')
    list_filter = ('status', 'provider')
    search_fields = ('email',)
    readonly_fields = ('checked_at',)


@admin.register(OutreachCampaign)
class OutreachCampaignAdmin(admin.ModelAdmin):
    list_display = ('name', 'from_email', 'is_paused', 'pause_reason', 'updated_at')
    list_filter = ('is_paused',)
    search_fields = ('name', 'from_email')


@admin.register(OutreachSendLog)
class OutreachSendLogAdmin(admin.ModelAdmin):
    list_display = (
        'campaign',
        'recipient_email',
        'institution',
        'board',
        'email_domain_type',
        'template_variant',
        'provider',
        'status',
        'click_count',
        'sent_at',
        'first_clicked_at',
        'claimed_at',
    )
    list_filter = ('campaign', 'board', 'email_domain_type', 'template_variant', 'provider', 'status')
    search_fields = ('recipient_email', 'message_id', 'institution__name')
    readonly_fields = (
        'sent_at',
        'delivered_at',
        'first_clicked_at',
        'last_clicked_at',
        'claimed_at',
        'unsubscribed_at',
        'bounced_at',
        'complained_at',
    )


@admin.register(OutreachEvent)
class OutreachEventAdmin(admin.ModelAdmin):
    list_display = ('event_type', 'recipient_email', 'institution', 'campaign', 'created_at')
    list_filter = ('event_type', 'campaign')
    search_fields = ('recipient_email', 'institution__name')
    readonly_fields = ('created_at',)

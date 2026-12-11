"""
Email outreach, suppression, verification, and campaign tracking models.
"""
import uuid
from django.db import models


class EmailSuppression(models.Model):
    """
    Global suppression list. Any address present here is NEVER emailed
    by outreach campaigns (unsubscribes, hard bounces, spam complaints, invalid).
    """

    REASON_CHOICES = [
        ('UNSUBSCRIBED', 'Unsubscribed'),
        ('BOUNCE_HARD', 'Hard Bounce'),
        ('BOUNCE_SOFT', 'Soft Bounce'),
        ('COMPLAINT', 'Spam Complaint'),
        ('INVALID', 'Failed Verification'),
        ('MANUAL', 'Manual Suppression'),
    ]

    email = models.EmailField(unique=True, db_index=True)
    reason = models.CharField(max_length=20, choices=REASON_CHOICES, default='UNSUBSCRIBED')
    source = models.CharField(max_length=50, blank=True, default='manual')
    details = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'email_suppressions'
        ordering = ['-created_at']
        verbose_name = 'Email Suppression'
        verbose_name_plural = 'Email Suppressions'

    def save(self, *args, **kwargs):
        self.email = (self.email or '').strip().lower()
        super().save(*args, **kwargs)

    def __str__(self):
        return f'{self.email} ({self.reason})'


class EmailVerificationStatus(models.Model):
    """
    Stores third-party email validation results (e.g., MillionVerifier, ZeroBounce)
    so campaigns only send to confirmed valid addresses.
    """

    STATUS_CHOICES = [
        ('UNVERIFIED', 'Unverified'),
        ('VALID', 'Valid'),
        ('INVALID', 'Invalid'),
        ('CATCH_ALL', 'Catch-All / Risky'),
        ('DISPOSABLE', 'Disposable'),
        ('UNKNOWN', 'Unknown'),
    ]

    email = models.EmailField(unique=True, db_index=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='UNVERIFIED', db_index=True)
    provider = models.CharField(max_length=50, blank=True)
    checked_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'email_verification_statuses'
        ordering = ['-checked_at']
        verbose_name = 'Email Verification Status'
        verbose_name_plural = 'Email Verification Statuses'

    def save(self, *args, **kwargs):
        self.email = (self.email or '').strip().lower()
        super().save(*args, **kwargs)

    def __str__(self):
        return f'{self.email} [{self.status}]'


class OutreachCampaign(models.Model):
    """
    Tracks a phased outreach campaign (e.g., school-claim-2026) and supports
    automatic safety pausing when bounce or complaint thresholds are exceeded.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=120, unique=True)
    subject_template = models.CharField(
        max_length=255,
        default="Claim {school_name}'s official page on AcadWorld",
    )
    from_email = models.CharField(
        max_length=255,
        default='AcadWorld Team <info@joinacadworld.com>',
    )
    reply_to = models.EmailField(default='info@joinacadworld.com')
    is_paused = models.BooleanField(default=False)
    pause_reason = models.CharField(max_length=255, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'outreach_campaigns'
        ordering = ['-created_at']

    def __str__(self):
        state = 'PAUSED' if self.is_paused else 'ACTIVE'
        return f'{self.name} ({state})'


class OutreachSendLog(models.Model):
    """
    Audit log of every outreach email attempted per campaign.
    The unique constraint on (campaign, recipient_email) prevents accidental
    duplicate sends to the same address across daily batches.
    """

    PROVIDER_CHOICES = [
        ('titan', 'Titan / GoDaddy SMTP'),
        ('ses', 'Amazon SES'),
        ('console', 'Console (Dry/Local)'),
    ]

    STATUS_CHOICES = [
        ('SENT', 'Sent'),
        ('FAILED', 'Failed'),
        ('BOUNCED', 'Bounced'),
        ('COMPLAINED', 'Complained'),
        ('UNSUBSCRIBED', 'Unsubscribed'),
        ('CLAIMED', 'Claimed'),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    campaign = models.ForeignKey(
        OutreachCampaign,
        on_delete=models.CASCADE,
        related_name='logs',
    )
    institution = models.ForeignKey(
        'institutions.Institution',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='outreach_logs',
    )
    recipient_email = models.EmailField(db_index=True)
    provider = models.CharField(max_length=20, choices=PROVIDER_CHOICES, default='ses')
    message_id = models.CharField(max_length=255, blank=True, db_index=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='SENT', db_index=True)
    error_message = models.TextField(blank=True)
    sent_at = models.DateTimeField(auto_now_add=True, db_index=True)
    claimed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = 'outreach_send_logs'
        ordering = ['-sent_at']
        constraints = [
            models.UniqueConstraint(
                fields=['campaign', 'recipient_email'],
                name='unique_campaign_recipient_email',
            )
        ]

    def save(self, *args, **kwargs):
        self.recipient_email = (self.recipient_email or '').strip().lower()
        super().save(*args, **kwargs)

    def __str__(self):
        return f'{self.campaign.name} -> {self.recipient_email} ({self.status})'

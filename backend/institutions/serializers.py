"""
Serializers for Institution Pages
"""
from rest_framework import serializers
from django.contrib.auth import get_user_model
from .models import (
    Institution, Campus, Course, Accreditation, InstitutionStats,
    InstitutionContact, InstitutionAcademic, InstitutionInfrastructure, InstitutionSocial
)

User = get_user_model()

PRINCIPAL_INSTITUTION_FIELDS = ('poc_name', 'poc_designation', 'poc_email', 'poc_phone')
PRINCIPAL_CAMPUS_FIELDS = ('head_name', 'head_designation')


def is_platform_admin(user):
    """Return True if user is a platform admin (staff, superuser, or SUPER_ADMIN/ADMIN)."""
    if not user or not getattr(user, 'is_authenticated', False):
        return False
    return bool(
        getattr(user, 'is_staff', False)
        or getattr(user, 'is_superuser', False)
        or getattr(user, 'user_type', None) in ('SUPER_ADMIN', 'ADMIN')
    )


class PrincipalVisibilityMixin:
    """
    Restrict principal / head-of-school personal fields to platform admins
    and owners/admins of the institution page.
    """

    def _can_view_principal_details(self, institution):
        request = self.context.get('request')
        user = getattr(request, 'user', None)
        if not user or not getattr(user, 'is_authenticated', False):
            return False
        if is_platform_admin(user):
            return True
        if institution is None:
            return False
        if institution.created_by_id == user.id:
            return True
        if not hasattr(self, '_administered_institution_ids'):
            self._administered_institution_ids = set(
                user.administered_institutions.values_list('id', flat=True)
            )
        return institution.id in self._administered_institution_ids


class InstitutionAdminSerializer(serializers.ModelSerializer):
    """Minimal user info for admin list"""
    class Meta:
        model = User
        fields = ['id', 'username', 'email']


class CampusSerializer(PrincipalVisibilityMixin, serializers.ModelSerializer):
    """Serializer for Campus details"""
    class Meta:
        model = Campus
        fields = [
            'id', 'name', 'code', 'campus_type', 'status',
            'city', 'state', 'country', 'pincode',
            'email', 'phone', 'head_name', 'head_designation'
        ]

    def to_representation(self, instance):
        data = super().to_representation(instance)
        if not self._can_view_principal_details(instance.institution):
            for field in PRINCIPAL_CAMPUS_FIELDS:
                data.pop(field, None)
        return data


class CourseSerializer(serializers.ModelSerializer):
    """Serializer for Courses"""
    class Meta:
        model = Course
        fields = ['id', 'name', 'level', 'stream', 'duration']


class AccreditationSerializer(serializers.ModelSerializer):
    """Serializer for Accreditation"""
    class Meta:
        model = Accreditation
        fields = ['id', 'authority_name', 'grade', 'valid_until', 'doc_link']


class InstitutionStatsSerializer(serializers.ModelSerializer):
    """Serializer for Institution Stats"""
    class Meta:
        model = InstitutionStats
        fields = [
            'avg_annual_admissions', 'pass_percentage', 
            'placement_assistance', 'top_recruiters'
        ]


class InstitutionListSerializer(PrincipalVisibilityMixin, serializers.ModelSerializer):
    """Serializer for listing institutions (lightweight for 30k+ directory)"""
    follower_count = serializers.SerializerMethodField()
    alumni_count = serializers.SerializerMethodField()
    is_following = serializers.SerializerMethodField()
    board_affiliation = serializers.SerializerMethodField()
    is_verified = serializers.BooleanField(read_only=True)

    class Meta:
        model = Institution
        fields = [
            'id', 'name', 'brand_name', 'slug', 'institution_type', 'sub_type',
            'registration_number', 'poc_name',
            'logo', 'tagline', 'city', 'state', 'country', 'pincode', 'website',
            'establishment_year', 'ownership_type', 'data_source',
            'profile_completion_percentage', 'status', 'is_verified',
            'board_affiliation', 'follower_count', 'alumni_count', 'is_following'
        ]

    def get_follower_count(self, obj):
        if hasattr(obj, 'follower_count'):
            return obj.follower_count
        return obj.followers.count()

    def get_alumni_count(self, obj):
        if hasattr(obj, 'alumni_count'):
            return obj.alumni_count
        return obj.alumni_education.values('profile__user').distinct().count()

    def get_board_affiliation(self, obj):
        try:
            boards = obj.academic_details.boards_affiliations
            if boards:
                return ', '.join(boards)
        except Exception:
            pass
        return obj.sub_type or ''

    def get_is_following(self, obj):
        request = self.context.get('request')
        if request and request.user.is_authenticated:
            return obj.followers.filter(id=request.user.id).exists()
        return False

    def to_representation(self, instance):
        data = super().to_representation(instance)
        if not self._can_view_principal_details(instance):
            for field in PRINCIPAL_INSTITUTION_FIELDS:
                data.pop(field, None)
        return data


class InstitutionDetailSerializer(PrincipalVisibilityMixin, serializers.ModelSerializer):
    """Full serializer for institution details"""
    follower_count = serializers.IntegerField(read_only=True)
    alumni_count = serializers.IntegerField(read_only=True)
    admin_count = serializers.IntegerField(read_only=True)
    is_following = serializers.SerializerMethodField()
    is_admin = serializers.SerializerMethodField()
    founded_year = serializers.IntegerField(source='establishment_year', read_only=True)
    boards_affiliations = serializers.SerializerMethodField()
    levels_offered = serializers.SerializerMethodField()
    facilities = serializers.SerializerMethodField()

    admins = InstitutionAdminSerializer(many=True, read_only=True)
    campuses = CampusSerializer(many=True, read_only=True)
    courses = CourseSerializer(many=True, read_only=True)
    accreditations = AccreditationSerializer(many=True, read_only=True)
    stats = InstitutionStatsSerializer(read_only=True)

    created_by_username = serializers.CharField(source='created_by.username', read_only=True)

    class Meta:
        model = Institution
        fields = [
            'id', 'name', 'brand_name', 'slug', 'institution_type', 'sub_type', 'ownership_type',
            'registration_number',
            'logo', 'cover_image', 'tagline', 'description', 'vision_mission',
            'website', 'establishment_year', 'founded_year',
            'address', 'city', 'state', 'country', 'pincode', 'google_maps_link',
            'official_email', 'official_phone', 'poc_name', 'poc_designation', 'poc_email', 'poc_phone',
            'social_links', 'boards_affiliations', 'levels_offered', 'facilities',
            'profile_completion_percentage', 'data_source',
            'status', 'verified_domain',
            'follower_count', 'alumni_count', 'admin_count',
            'is_following', 'is_admin', 'admins',
            'campuses', 'courses', 'accreditations', 'stats',
            'created_by', 'created_by_username',
            'created_at', 'last_updated_date'
        ]
        read_only_fields = ['id', 'slug', 'status', 'verified_domain', 'created_by', 'created_at', 'last_updated_date']

    def get_boards_affiliations(self, obj):
        try:
            return obj.academic_details.boards_affiliations or []
        except Exception:
            return [obj.sub_type] if obj.sub_type else []

    def get_levels_offered(self, obj):
        try:
            return obj.academic_details.levels_offered or []
        except Exception:
            return []

    def get_facilities(self, obj):
        facility_labels = [
            ('has_library', 'Library'),
            ('has_computer_lab', 'Computer Lab'),
            ('has_science_lab', 'Science Lab'),
            ('has_sports_facility', 'Sports'),
            ('has_playground', 'Playground'),
            ('has_auditorium', 'Auditorium'),
            ('has_cafeteria', 'Cafeteria'),
            ('has_hostel', 'Hostel / Boarding'),
            ('has_transport', 'School Transport'),
            ('has_smart_class', 'Smart Classrooms'),
            ('has_wifi', 'Wi-Fi Campus'),
            ('has_air_conditioning', 'Air Conditioned'),
        ]
        found = []
        for campus in obj.campuses.all():
            infra = getattr(campus, 'infrastructure', None)
            if not infra:
                continue
            for attr, label in facility_labels:
                if getattr(infra, attr, False) and label not in found:
                    found.append(label)
        return found

    def get_is_following(self, obj):
        request = self.context.get('request')
        if request and request.user.is_authenticated:
            return obj.followers.filter(id=request.user.id).exists()
        return False

    def get_is_admin(self, obj):
        request = self.context.get('request')
        if request and request.user.is_authenticated:
            return obj.admins.filter(id=request.user.id).exists()
        return False

    def to_representation(self, instance):
        data = super().to_representation(instance)
        if not self._can_view_principal_details(instance):
            for field in PRINCIPAL_INSTITUTION_FIELDS:
                data.pop(field, None)
        return data


class InstitutionCreateSerializer(serializers.ModelSerializer):
    """Serializer for creating a new institution page"""
    
    class Meta:
        model = Institution
        fields = [
            'name', 'brand_name', 'institution_type', 'ownership_type',
            'logo', 'cover_image', 'tagline', 'description', 
            'website', 'establishment_year', 
            'address', 'city', 'state', 'country', 'pincode',
            'official_email', 'official_phone'
        ]
    
    def validate_name(self, value):
        # Check for duplicates (case-insensitive)
        if Institution.objects.filter(name__iexact=value).exists():
            raise serializers.ValidationError("An institution with this name already exists.")
        return value
    
    def create(self, validated_data):
        user = self.context['request'].user
        
        # Create the institution
        institution = Institution.objects.create(
            created_by=user,
            **validated_data
        )
        
        # Add creator as admin
        institution.admins.add(user)
        
        # Create default Main Campus
        Campus.objects.create(
            institution=institution,
            name="Main Campus",
            city=validated_data.get('city', ''),
            state=validated_data.get('state', ''),
            country=validated_data.get('country', 'India'),
            pincode=validated_data.get('pincode', ''),
            address=validated_data.get('address', ''),
            email=validated_data.get('official_email', ''),
            phone=validated_data.get('official_phone', ''),
            campus_type='MAIN'
        )
        
        return institution


class InstitutionUpdateSerializer(serializers.ModelSerializer):
    """Serializer for updating institution details (admin only)"""
    
    class Meta:
        model = Institution
        fields = [
            'name', 'brand_name', 'institution_type', 'ownership_type',
            'logo', 'cover_image', 'tagline', 'description', 'vision_mission',
            'website', 'establishment_year', 
            'address', 'city', 'state', 'country', 'pincode',
            'official_email', 'official_phone', 
            'fee_range', 'is_scholarship_available'
        ]
    
    def validate_name(self, value):
        instance = self.instance
        if Institution.objects.filter(name__iexact=value).exclude(pk=instance.pk).exists():
            raise serializers.ValidationError("An institution with this name already exists.")
        return value


class AlumniSerializer(serializers.Serializer):
    """Serializer for alumni list (users who studied at institution)"""
    id = serializers.IntegerField()
    username = serializers.CharField()
    full_name = serializers.SerializerMethodField()
    profile_photo = serializers.SerializerMethodField()
    headline = serializers.SerializerMethodField()
    graduation_year = serializers.IntegerField(allow_null=True)
    degree = serializers.CharField(allow_blank=True)
    field_of_study = serializers.CharField(allow_blank=True)
    
    def get_full_name(self, obj):
        if hasattr(obj, 'teacher_profile'):
            return obj.teacher_profile.full_name
        return obj.username
    
    def get_profile_photo(self, obj):
        if hasattr(obj, 'teacher_profile') and obj.teacher_profile.profile_photo:
            request = self.context.get('request')
            if request:
                return request.build_absolute_uri(obj.teacher_profile.profile_photo.url)
            return obj.teacher_profile.profile_photo.url
        return None
    
    def get_headline(self, obj):
        if hasattr(obj, 'teacher_profile'):
            return obj.teacher_profile.headline
        return ''

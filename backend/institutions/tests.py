from django.contrib.auth import get_user_model
from django.test import TestCase
from rest_framework.test import APIClient

from institutions.models import Institution, Campus
from profiles.models import InstitutionProfile, InstitutionCampus

User = get_user_model()

INSTITUTION_PRINCIPAL_FIELDS = ('poc_name', 'poc_designation', 'poc_email', 'poc_phone')
CAMPUS_PRINCIPAL_FIELDS = ('head_name', 'head_designation')
PROFILE_CAMPUS_PRINCIPAL_FIELDS = ('campus_head_name', 'campus_head_designation')


class PrincipalDetailsVisibilityTests(TestCase):
    """Verify principal/head details are visible ONLY to platform admins and page owners."""

    def setUp(self):
        self.client = APIClient()

        self.educator = User.objects.create_user(
            username='educator1',
            email='educator1@example.com',
            password='password123',
            user_type='EDUCATOR',
        )
        self.owner_a = User.objects.create_user(
            username='owner_a',
            email='owner_a@example.com',
            password='password123',
            user_type='INSTITUTION',
        )
        self.owner_b = User.objects.create_user(
            username='owner_b',
            email='owner_b@example.com',
            password='password123',
            user_type='INSTITUTION',
        )
        self.creator_only = User.objects.create_user(
            username='creator_only',
            email='creator_only@example.com',
            password='password123',
            user_type='INSTITUTION',
        )
        self.super_admin = User.objects.create_user(
            username='superadmin1',
            email='superadmin1@example.com',
            password='password123',
            user_type='SUPER_ADMIN',
        )
        self.staff_admin = User.objects.create_user(
            username='staffadmin1',
            email='staffadmin1@example.com',
            password='password123',
            user_type='EDUCATOR',
            is_staff=True,
        )

        # Institution A (owned by owner_a via admins M2M)
        self.inst_a = Institution.objects.create(
            name='Alpha Public School',
            slug='alpha-public-school',
            status='VERIFIED',
            city='Mumbai',
            state='Maharashtra',
            official_email='info@alpha.edu',
            official_phone='02212345678',
            poc_name='Dr. Principal Alpha',
            poc_designation='Principal / Head of School',
            poc_email='principal.alpha@personal.com',
            poc_phone='9876543210',
        )
        self.inst_a.admins.add(self.owner_a)
        self.campus_a = Campus.objects.create(
            institution=self.inst_a,
            name='Alpha Main Campus',
            address='123 Alpha Rd',
            city='Mumbai',
            state='Maharashtra',
            pincode='400001',
            email='campus@alpha.edu',
            phone='02212345678',
            head_name='Dr. Principal Alpha',
            head_designation='Principal',
        )

        # Institution B (owned by creator_only via created_by)
        self.inst_b = Institution.objects.create(
            name='Beta Academy',
            slug='beta-academy',
            status='VERIFIED',
            city='Pune',
            state='Maharashtra',
            created_by=self.creator_only,
            poc_name='Mrs. Principal Beta',
            poc_designation='Head of School',
            poc_email='principal.beta@personal.com',
            poc_phone='9123456780',
        )
        self.campus_b = Campus.objects.create(
            institution=self.inst_b,
            name='Beta Main Campus',
            address='456 Beta Rd',
            city='Pune',
            state='Maharashtra',
            pincode='411001',
            head_name='Mrs. Principal Beta',
            head_designation='Head of School',
        )

        # InstitutionProfile (profiles app) owned by owner_a (signal auto-creates on user save)
        self.profile_a, _ = InstitutionProfile.objects.update_or_create(
            user=self.owner_a,
            defaults={
                'institution_name': 'Alpha Profile School',
                'is_verified': True,
                'poc_name': 'Dr. Profile Principal',
                'poc_designation': 'Principal',
            },
        )
        self.profile_campus_a = InstitutionCampus.objects.create(
            institution=self.profile_a,
            campus_name='Alpha North',
            city='Mumbai',
            state='Maharashtra',
            campus_head_name='Dr. Campus Head',
            campus_head_designation='Vice Principal',
        )

    def _assert_no_principal_fields_in_institution(self, data):
        for field in INSTITUTION_PRINCIPAL_FIELDS:
            self.assertNotIn(field, data, f'Field {field} should be hidden')
        for campus in data.get('campuses', []):
            for field in CAMPUS_PRINCIPAL_FIELDS:
                self.assertNotIn(field, campus, f'Campus field {field} should be hidden')

    def _assert_principal_fields_in_institution_detail(self, data, inst):
        self.assertEqual(data.get('poc_name'), inst.poc_name)
        self.assertEqual(data.get('poc_designation'), inst.poc_designation)
        self.assertEqual(data.get('poc_email'), inst.poc_email)
        self.assertEqual(data.get('poc_phone'), inst.poc_phone)
        self.assertTrue(len(data.get('campuses', [])) > 0)
        self.assertEqual(data['campuses'][0].get('head_name'), inst.campuses.first().head_name)
        self.assertEqual(data['campuses'][0].get('head_designation'), inst.campuses.first().head_designation)

    def _extract_results(self, response_data):
        return response_data['results'] if isinstance(response_data, dict) and 'results' in response_data else response_data

    def test_anonymous_cannot_see_principal_details(self):
        list_resp = self.client.get('/api/institutions/')
        self.assertEqual(list_resp.status_code, 200)
        for item in self._extract_results(list_resp.data):
            self._assert_no_principal_fields_in_institution(item)

        detail_resp = self.client.get(f'/api/institutions/{self.inst_a.slug}/')
        self.assertEqual(detail_resp.status_code, 200)
        self._assert_no_principal_fields_in_institution(detail_resp.data)
        # Non-principal official school info remains visible
        self.assertEqual(detail_resp.data.get('official_email'), 'info@alpha.edu')

    def test_educator_cannot_see_principal_details_anywhere(self):
        self.client.force_authenticate(user=self.educator)

        list_resp = self.client.get('/api/institutions/')
        self.assertEqual(list_resp.status_code, 200)
        for item in self._extract_results(list_resp.data):
            self._assert_no_principal_fields_in_institution(item)

        detail_resp = self.client.get(f'/api/institutions/{self.inst_a.slug}/')
        self.assertEqual(detail_resp.status_code, 200)
        self._assert_no_principal_fields_in_institution(detail_resp.data)

        campuses_resp = self.client.get(f'/api/institutions/campuses/?institution={self.inst_a.slug}')
        self.assertEqual(campuses_resp.status_code, 200)
        for campus in self._extract_results(campuses_resp.data):
            for field in CAMPUS_PRINCIPAL_FIELDS:
                self.assertNotIn(field, campus)

        prof_detail = self.client.get(f'/api/profiles/institution/{self.profile_a.id}/')
        self.assertEqual(prof_detail.status_code, 200)
        self.assertNotIn('poc_name', prof_detail.data)
        self.assertNotIn('poc_designation', prof_detail.data)
        for campus in prof_detail.data.get('campuses', []):
            for field in PROFILE_CAMPUS_PRINCIPAL_FIELDS:
                self.assertNotIn(field, campus)

        prof_list = self.client.get('/api/profiles/institutions/')
        self.assertEqual(prof_list.status_code, 200)
        for item in self._extract_results(prof_list.data):
            self.assertNotIn('poc_name', item)
            self.assertNotIn('poc_designation', item)
            for campus in item.get('campuses', []):
                for field in PROFILE_CAMPUS_PRINCIPAL_FIELDS:
                    self.assertNotIn(field, campus)

    def test_other_institution_owner_cannot_see_another_schools_principal_details(self):
        self.client.force_authenticate(user=self.owner_b)

        detail_resp = self.client.get(f'/api/institutions/{self.inst_a.slug}/')
        self.assertEqual(detail_resp.status_code, 200)
        self._assert_no_principal_fields_in_institution(detail_resp.data)

        prof_detail = self.client.get(f'/api/profiles/institution/{self.profile_a.id}/')
        self.assertEqual(prof_detail.status_code, 200)
        self.assertNotIn('poc_name', prof_detail.data)
        for campus in prof_detail.data.get('campuses', []):
            for field in PROFILE_CAMPUS_PRINCIPAL_FIELDS:
                self.assertNotIn(field, campus)

    def test_page_owner_sees_own_principal_details_but_not_others(self):
        self.client.force_authenticate(user=self.owner_a)

        # List view: sees own inst_a poc_name, NOT inst_b poc_name
        list_resp = self.client.get('/api/institutions/')
        self.assertEqual(list_resp.status_code, 200)
        by_slug = {item['slug']: item for item in self._extract_results(list_resp.data)}
        self.assertEqual(by_slug[self.inst_a.slug].get('poc_name'), self.inst_a.poc_name)
        self.assertNotIn('poc_name', by_slug[self.inst_b.slug])

        # Detail view: sees own inst_a principal fields, NOT inst_b
        detail_a = self.client.get(f'/api/institutions/{self.inst_a.slug}/')
        self.assertEqual(detail_a.status_code, 200)
        self._assert_principal_fields_in_institution_detail(detail_a.data, self.inst_a)

        detail_b = self.client.get(f'/api/institutions/{self.inst_b.slug}/')
        self.assertEqual(detail_b.status_code, 200)
        self._assert_no_principal_fields_in_institution(detail_b.data)

        # Campus endpoint: sees own campus head, NOT other campus head
        camp_a = self.client.get(f'/api/institutions/campuses/?institution={self.inst_a.slug}')
        self.assertEqual(self._extract_results(camp_a.data)[0].get('head_name'), 'Dr. Principal Alpha')
        camp_b = self.client.get(f'/api/institutions/campuses/?institution={self.inst_b.slug}')
        self.assertNotIn('head_name', self._extract_results(camp_b.data)[0])

        # InstitutionProfile detail view: owner sees own poc & campus_head
        prof_detail = self.client.get(f'/api/profiles/institution/{self.profile_a.id}/')
        self.assertEqual(prof_detail.status_code, 200)
        self.assertEqual(prof_detail.data.get('poc_name'), 'Dr. Profile Principal')
        self.assertEqual(prof_detail.data.get('poc_designation'), 'Principal')
        self.assertEqual(prof_detail.data['campuses'][0].get('campus_head_name'), 'Dr. Campus Head')
        self.assertEqual(prof_detail.data['campuses'][0].get('campus_head_designation'), 'Vice Principal')

    def test_created_by_owner_sees_own_principal_details(self):
        self.client.force_authenticate(user=self.creator_only)
        detail_b = self.client.get(f'/api/institutions/{self.inst_b.slug}/')
        self.assertEqual(detail_b.status_code, 200)
        self._assert_principal_fields_in_institution_detail(detail_b.data, self.inst_b)

    def test_platform_admins_can_see_all_principal_details(self):
        for admin_user in (self.super_admin, self.staff_admin):
            self.client.force_authenticate(user=admin_user)

            list_resp = self.client.get('/api/institutions/')
            self.assertEqual(list_resp.status_code, 200)
            by_slug = {item['slug']: item for item in self._extract_results(list_resp.data)}
            self.assertEqual(by_slug[self.inst_a.slug].get('poc_name'), self.inst_a.poc_name)
            self.assertEqual(by_slug[self.inst_b.slug].get('poc_name'), self.inst_b.poc_name)

            detail_a = self.client.get(f'/api/institutions/{self.inst_a.slug}/')
            self.assertEqual(detail_a.status_code, 200)
            self._assert_principal_fields_in_institution_detail(detail_a.data, self.inst_a)

            camp_a = self.client.get(f'/api/institutions/campuses/?institution={self.inst_a.slug}')
            self.assertEqual(self._extract_results(camp_a.data)[0].get('head_name'), 'Dr. Principal Alpha')

            prof_detail = self.client.get(f'/api/profiles/institution/{self.profile_a.id}/')
            self.assertEqual(prof_detail.status_code, 200)
            self.assertEqual(prof_detail.data.get('poc_name'), 'Dr. Profile Principal')
            self.assertEqual(prof_detail.data['campuses'][0].get('campus_head_name'), 'Dr. Campus Head')

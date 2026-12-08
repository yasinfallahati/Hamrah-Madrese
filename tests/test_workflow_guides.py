import json
import re
from pathlib import Path
from xml.etree import ElementTree

from django.contrib.auth import get_user_model
from django.contrib.staticfiles import finders
from django.test import TestCase
from django.urls import reverse

from deputy.models import School, SchoolAccount
from deputy.workflow_guides import GUIDES


class WorkflowGuideTests(TestCase):
    def test_public_hub_catalog_and_home_link_to_each_lesson(self):
        for route in ("workflow_guides_index", "catalog", "home"):
            response = self.client.get(reverse(route))
            self.assertContains(response, reverse("workflow_guides_index"))
            for guide in GUIDES:
                self.assertContains(response, reverse("workflow_guide_detail", args=[guide.slug]))

    def test_each_watch_page_has_video_caption_and_written_steps(self):
        for guide in GUIDES:
            with self.subTest(slug=guide.slug):
                path = reverse("workflow_guide_detail", args=[guide.slug])
                response = self.client.get(path)
                self.assertContains(response, guide.title)
                self.assertContains(response, 'content="index,follow"')
                self.assertContains(response, f'href="http://testserver{path}"')
                self.assertContains(response, "<video ", count=1)
                self.assertContains(response, f"/static/{guide.video}")
                self.assertContains(response, f"/static/{guide.poster}")
                self.assertContains(response, f"/static/{guide.captions}")
                self.assertContains(response, 'srclang="fa"')
                self.assertContains(response, guide.steps[0][0])
                text = response.content.decode()
                graph = json.loads(re.search(r'<script type="application/ld\+json">(.*?)</script>', text, re.S)[1])["@graph"]
                video = next(node for node in graph if node["@type"] == "VideoObject")
                self.assertEqual(video["contentUrl"], f"http://testserver/static/{guide.video}")
                self.assertEqual(video["thumbnailUrl"], f"http://testserver/static/{guide.poster}")
                self.assertEqual(video["duration"], f"PT{guide.duration}S")
                self.assertEqual(graph[0]["mainEntity"]["@id"], video["@id"])

    def test_media_package_is_available_to_collectstatic(self):
        for guide in GUIDES:
            for file in (guide.video, guide.poster, guide.captions):
                self.assertIsNotNone(finders.find(file), file)
            video = Path(finders.find(guide.video)).read_bytes()
            self.assertIn(b"ftyp", video[:32])
            self.assertIn(b"moov", video[:64000])
            poster = Path(finders.find(guide.poster)).read_bytes()
            self.assertEqual(poster[:4], b"RIFF")
            self.assertEqual(poster[8:12], b"WEBP")
            caption = Path(finders.find(guide.captions)).read_text(encoding="utf-8")
            self.assertTrue(caption.startswith("WEBVTT\n"))
            self.assertIn("00:00:26.000", caption)

    def test_video_sitemap_only_exposes_public_watch_pages(self):
        namespace = {"s": "http://www.sitemaps.org/schemas/sitemap/0.9", "v": "http://www.google.com/schemas/sitemap-video/1.1"}
        response = self.client.get(reverse("sitemap_xml"))
        records = {node.findtext("s:loc", namespaces=namespace): node
                   for node in ElementTree.fromstring(response.content).findall("s:url", namespace)}
        self.assertIn("http://testserver" + reverse("online_class_guide"), records)
        self.assertNotContains(response, "http://testserver/parents/")
        self.assertNotContains(response, "http://testserver/school-manager/")
        robots = self.client.get(reverse("robots_txt"))
        for guide in GUIDES:
            path = reverse("workflow_guide_detail", args=[guide.slug])
            node = records[f"http://testserver{path}"]
            self.assertEqual(node.findtext("v:video/v:content_loc", namespaces=namespace), f"http://testserver/static/{guide.video}")
            self.assertEqual(node.findtext("v:video/v:duration", namespaces=namespace), str(guide.duration))
            self.assertContains(robots, f"Allow: {path}$")
        self.assertEqual(self.client.get(reverse("workflow_guide_detail", args=["unlisted"])).status_code, 404)

    def test_panels_keep_access_controls_and_link_to_safe_public_guide(self):
        school = School.objects.create(name="dots tutorial smoke")
        manager = get_user_model().objects.create_user("test-manager-tutorial")
        deputy = get_user_model().objects.create_user("test-deputy-tutorial")
        SchoolAccount.objects.create(user=manager, school=school, role=SchoolAccount.MANAGER)
        SchoolAccount.objects.create(user=deputy, school=school, role=SchoolAccount.DEPUTY, feature_flags=[])
        self.client.force_login(deputy)
        self.assertEqual(self.client.get(reverse("school_manager")).status_code, 403)
        self.assertEqual(self.client.get(reverse("parent_portal:school")).status_code, 403)
        self.client.force_login(manager)
        panels = {
            "school_manager": "school-manager",
            "deputy_work_inbox": "work-inbox",
            "teacher_substitutions": "substitutions",
            "parent_portal:school": "parent-portal",
        }
        for route, slug in panels.items():
            response = self.client.get(reverse(route))
            self.assertContains(response, f"{reverse('workflow_guide_detail', args=[slug])}#steps")
            self.assertIn("noindex", response.headers.get("X-Robots-Tag", ""))
        self.client.logout()
        self.assertContains(self.client.get(reverse("school_registration")), "/school-workflows/school-registration/#steps")

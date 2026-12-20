from django.contrib.gis.db import models
from django.contrib.gis.geos import Point
from django.db import connection
from django.test import TestCase


class SpatialTestPoint(models.Model):
    name = models.CharField(max_length=100)
    location = models.PointField(srid=4326)

    class Meta:
        app_label = "core"
        db_table = "core_spatial_test_point"
        managed = False


class PostGISIntegrationTest(TestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()

        with connection.schema_editor() as schema_editor:
            schema_editor.create_model(SpatialTestPoint)

    @classmethod
    def tearDownClass(cls):
        with connection.schema_editor() as schema_editor:
            schema_editor.delete_model(SpatialTestPoint)

        super().tearDownClass()

    def test_point_can_be_saved_and_queried(self):
        point = Point(36.8219, -1.2921, srid=4326)

        SpatialTestPoint.objects.create(
            name="Nairobi test location",
            location=point,
        )

        result = SpatialTestPoint.objects.get(
            location__intersects=point,
        )

        self.assertEqual(result.name, "Nairobi test location")
        self.assertAlmostEqual(result.location.x, 36.8219, places=4)
        self.assertAlmostEqual(result.location.y, -1.2921, places=4)

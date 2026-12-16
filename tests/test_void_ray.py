import unittest

from wowcli.gameplay import void_ray


class VoidRayTests(unittest.TestCase):
    def test_geometry_uses_frontal_cone_and_close_range_allowance(self):
        origin = (0, 0, 0)
        for point, inside in (((14, 7, 0), True), ((14, 9, 0), False), ((1, 3, 0), True),
                              ((-1, 1, 0), False), ((22, 0, 0), False), ((0, 0, 24), False)):
            with self.subTest(point=point):
                self.assertEqual(void_ray._geometry(origin, 0, point, 1.5, 1.5)[2], inside)

    def test_cast_range_allows_target_reach(self):
        origin = (0, 0, 0)
        self.assertTrue(void_ray._geometry(origin, 0, (21, 0, 0), 1.5, 1.5)[2])
        self.assertFalse(void_ray._geometry(origin, 0, (21.5, 0, 0), 1.5, 1.5)[2])

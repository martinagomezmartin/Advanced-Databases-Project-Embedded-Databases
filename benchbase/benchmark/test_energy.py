import unittest

from energy import interval


class PackageEnergyTests(unittest.TestCase):
    def setUp(self):
        self.samples = [
            dict(utc_ns=i * 10**9, meter_time_100ns=i * 10**7,
                 energy_pwh=i * 10**9, channel="RAPL_Package0_PKG")
            for i in range(5)
        ]

    def test_interpolated_counter_delta_and_boundary_uncertainty(self):
        value = interval(self.samples, 500_000_000, 2_500_000_000)
        self.assertEqual(value["status"], "measured_interpolated")
        self.assertAlmostEqual(value["energy_j"], 7.2)
        self.assertAlmostEqual(value["average_power_w"], 3.6)
        self.assertAlmostEqual(value["timing_uncertainty_j"], 7.2)

    def test_missing_brackets_gaps_and_resets_remain_blank(self):
        self.assertIsNone(interval(self.samples, 0, 10**9)["energy_j"])
        self.assertIsNone(interval(self.samples[:1] + self.samples[3:], 5*10**8, 3*10**9)["energy_j"])
        self.samples[2]["energy_pwh"] = 0
        self.assertEqual(interval(self.samples, 5*10**8, 3*10**9)["status"], "invalid_samples")

import struct
import unittest
from unittest.mock import Mock
from rpi import pi_imu


class ImuCheck(unittest.TestCase):
    def test_imu_a_profile(self):
        from unittest.mock import patch
        raw = dict(status="SAMPLES_RECEIVED",accel_range_g=2,gyro_range_dps=250,
                   accel_mean_g=[.15677,.05844,1.05267])
        with patch("rpi.pi_imu.sample",return_value=raw):
            out = pi_imu.calibrated_sample(None)
            self.assertAlmostEqual(out["corrected_mean_vector_norm_g"],1.00924752,7)
            raw["accel_range_g"]=4
            self.assertEqual(pi_imu.calibrated_sample(None)["status"],"PROFILE_RANGE_MISMATCH")

    def test_stationary_poses(self):
        import io,contextlib
        flat = dict(status="SAMPLES_RECEIVED",accel_mean_g=[0,0,1],gyro_mean_dps=[1,0,-1],
                    gyro_scatter_dps=.2,accel_scatter_g=.005,acc_norm_mean_g=1,clipped=False,
                    gyro_range_dps=250,accel_range_g=2)
        tilted = dict(flat,accel_mean_g=[.707,0,.707])
        for middle,end,expected in [(flat,flat,"NO_CLEAR_TILT"),(tilted,flat,"TILT_AND_RETURN"),
                (tilted,tilted,"BASELINE_NOT_RESTORED"),(dict(tilted,gyro_scatter_dps=6),flat,"UNSTABLE_POSE")]:
            with contextlib.redirect_stdout(io.StringIO()):
                out = pi_imu.pose_test(Mock(side_effect=[flat,middle,end]), lambda _:"")
            self.assertEqual(out["status"],expected)
        read = Mock()
        self.assertEqual(pi_imu.pose_test(read,lambda _:"q")["status"],"CANCELLED")
        read.assert_not_called()

    def test_relative_motion(self):
        base = dict(accel_mean_g=[0,0,1.066], gyro_mean_dps=[1.03,.05,-1.03],
                    gyro_scatter_dps=.2, accel_scatter_g=.005, acc_norm_mean_g=1.066,clipped=False)
        for updates, expected in [({},"STILL"), (dict(gyro_scatter_dps=8),"ROTATION"),
                                  (dict(accel_scatter_g=.1),"MOTION_OR_VIBRATION"),
                                  (dict(accel_mean_g=[.533,0,.923]),"TILTED_STILL"),
                                  (dict(clipped=True),"CLIPPED")]:
            self.assertEqual(pi_imu.classify(base,dict(base,**updates))["state"],expected)

    def test_guided_test_uses_measurements_not_cues(self):
        import io,contextlib
        frames = [struct.pack(">7h",0,0,17460+i%2,0,135,7,-135) for i in range(1150)]
        bus = Mock()
        bus.read_byte_data.side_effect = lambda a,r: {0x75:0x70,0x6B:1,0x6C:0,0x1B:0,0x1C:0}[r]
        bus.read_i2c_block_data.side_effect = frames
        with contextlib.redirect_stdout(io.StringIO()):
            result = pi_imu.motion_test(bus,lambda b,n:pi_imu.sample(b,n,lambda _:None))
        self.assertEqual(result["status"],"TEST_COMPLETE")
        self.assertEqual(list(result["window_counts"].values()),[{"STILL":8}]*5)

    def test_registers_and_scaling(self):
        bus = Mock(spec=["read_byte_data","read_i2c_block_data"])
        bus.read_byte_data.side_effect = lambda a,r: {0x75:0x70,0x6B:1,0x6C:0,0x1B:8,0x1C:8}[r]
        bus.read_i2c_block_data.side_effect = [
            struct.pack(">7h",0,0,z,20,-131,0,131) for z in [8191,8193]]
        out = pi_imu.sample(bus,2,lambda _:None)
        self.assertEqual(out["status"],"SAMPLES_RECEIVED")
        self.assertEqual(out["gyro_mean_dps"],[-2,0,2])
        self.assertEqual(out["acc_norm_mean_g"],1)
        bus.read_i2c_block_data.assert_called_with(0x68,0x3b,14)

    def test_abort_before_capture(self):
        for regs,status in [([0x68],"UNEXPECTED_ID"),([0x70,0x40],"ASLEEP"),
                            ([0x70,1,1],"LIMITED_MODE")]:
            bus = Mock()
            bus.read_byte_data.side_effect = regs
            self.assertEqual(pi_imu.sample(bus)["status"],status)
            bus.read_i2c_block_data.assert_not_called()

    def test_short_read(self):
        bus = Mock()
        bus.read_byte_data.side_effect = [0x70,1,0,0,0]
        bus.read_i2c_block_data.return_value = [0]*13
        self.assertEqual(pi_imu.sample(bus)["status"],"SHORT_READ")

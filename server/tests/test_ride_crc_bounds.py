import unittest
import struct
from avinox.ride_rec import parse_ride, FRAME_TYPE_SAMPLE
from avinox.duml_crc import duml_crc16

class TestRideCrcBounds(unittest.TestCase):
    def build_frame(self, payload: bytes, corrupt: bool = False) -> bytes:
        crc = duml_crc16(payload)
        if corrupt:
            crc = 0x0000
        return struct.pack("<HH", FRAME_TYPE_SAMPLE, len(payload)) + payload + struct.pack("<H", crc)

    def test_crc_rejection_and_bounds_recovery(self):
        header = struct.pack("<I", 0xA5A5A5A5) + b"\x00" * (251 - 4)
        good_payload = b"\x08\x01\x10\x02" # dummy protobuf varints
        
        good_frame = self.build_frame(good_payload, corrupt=False)
        bad_frame = self.build_frame(good_payload, corrupt=True)
        truncated_frame = good_frame[:-3] # cut off CRC and last byte of payload
        
        data = header + good_frame + bad_frame + truncated_frame
        
        ride = parse_ride(data)
        
        # We expect 1 valid sample, 1 warning for bad CRC, 1 warning for truncation
        self.assertEqual(len(ride.samples), 1)
        self.assertTrue(any("ungültige Prüfsumme" in w for w in ride.warnings))
        self.assertTrue(any("abgeschnitten" in w for w in ride.warnings))

if __name__ == "__main__":
    unittest.main()

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.error import HTTPError

import download_icon as icon


class CatalogTests(unittest.TestCase):
    def fake_links(self,url,missing_ok=False):
        if '/lv1/' in url and '/r/' not in url:
            if '/100/' in url:
                return {'100000/','85000/','5000/'}
            return {'0.01/','0.03/'}
        if url.endswith('/T_2M/r/'):
            return {'2026-12-12T18%3A00/','2026-12-12T12%3A00/','../','not-a-date'}
        return {'PT000H00M.grib2','PT003H00M.grib2','PT006H00M.grib2'}

    def test_complete_builds_pressure_pa_soil_depth_and_static_hour_zero(self):
        with patch.object(icon,'links',side_effect=self.fake_links):
            rows=icon.inventory('2026121218',[3,6])
        vals={(field,step,name):url for field,step,name,url in rows}
        self.assertTrue(any('/T/lvt1/100/lv1/85000/r/2026-12-12T18%3A00/s/PT003H00M.grib2' in u for u in vals.values()))
        self.assertTrue(any('/W_SO/lvt1/106/lv1/0.03/r/' in u for u in vals.values()))
        self.assertTrue(all(step is None and url.endswith('PT000H00M.grib2') for (field,step,_),url in vals.items() if field in icon.STATIC))
        self.assertEqual(len(vals),len(rows))

    def test_incomplete_required_file_fails_closed(self):
        def incomplete(url,missing_ok=False):
            if '/RELHUM/lvt1/100/lv1/85000/r/' in url:
                return {'PT003H00M.grib2'}
            return self.fake_links(url,missing_ok=missing_ok)
        with patch.object(icon,'links',side_effect=incomplete):
            with self.assertRaisesRegex(icon.IncompleteCycle,r'relhum 85000 sem \+006'):
                icon.inventory('2026121218',[3,6])

    def test_latest_ready_uses_previous_complete_cycle(self):
        with patch.object(icon,'links',side_effect=self.fake_links), patch.object(icon,'inventory',side_effect=[icon.IncompleteCycle('parcial'),[]]) as inventory:
            self.assertEqual(icon.latest_ready([3,6]),'2026121212')
            self.assertEqual(inventory.call_count,2)

    def test_dwd_raw_cache_rejects_truncated_or_html(self):
        with TemporaryDirectory() as tmp:
            p=Path(tmp)/'field.grib2'
            p.write_bytes(b'GRIB\x00\x00\x00\x02'+(20).to_bytes(8,'big')+b'7777')
            self.assertTrue(icon.valid_grib(p))
            p.write_bytes(p.read_bytes()[:-1])
            self.assertFalse(icon.valid_grib(p))
            p.write_bytes(b'<!doctype html>Error')
            self.assertFalse(icon.valid_grib(p))


if __name__=='__main__':
    unittest.main()


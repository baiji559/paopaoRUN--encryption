"""Offline checks of routing, camera mismatch rejection and worker shutdown."""
import json
import tempfile
import threading
import time
import unittest
from pathlib import Path
import numpy as np
from campus_controller import geometry_check, Shakes
from campus_routes import RoadGraph
from campus_vision import offset_point
from mumu_bridge import LAB, ROOT, mumu_bd09, checked_point, distance

class ControllerTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(dir=ROOT/'temp');self.folder=Path(self.temp.name)
    def tearDown(self):self.temp.cleanup()
    def graph(self,nodes,edges):
        path=self.folder/'graph.json';path.write_text(json.dumps({'nodes':nodes,'edges':edges}))
        return RoadGraph(path)
    def test_empirical_coordinate_reference(self):
        p=mumu_bd09({'longitude':121.17493234006596,'latitude':31.358094474389986})
        self.assertAlmostEqual(p['longitude'],121.18593463083792,places=8)
        self.assertAlmostEqual(p['latitude'],31.36238756039091,places=8)
    def test_nonfinite_coordinates_rejected(self):
        for value in (float('nan'),float('inf'),-181):
            with self.assertRaises(ValueError):checked_point({'longitude':value,'latitude':31})
    def test_projection_within_same_edge_uses_short_segment(self):
        a={'longitude':121.17,'latitude':31.35};b=offset_point(a,100,0)
        graph=self.graph({'a':a,'b':b},[['a','b']])
        route,stats=graph.route(offset_point(a,25,0),offset_point(a,75,0))
        self.assertAlmostEqual(stats['distance_m'],50,delta=.02)
        self.assertLessEqual(len(route),2)
    def test_disconnected_and_unmapped_targets_rejected(self):
        a={'longitude':121.17,'latitude':31.35}
        b=offset_point(a,100,0);c=offset_point(a,0,200);d=offset_point(a,100,200)
        graph=self.graph({'a':a,'b':b,'c':c,'d':d},[['a','b'],['c','d']])
        with self.assertRaisesRegex(ValueError,'disconnected'):graph.route(a,c)
        with self.assertRaisesRegex(ValueError,'too far'):graph.route(a,offset_point(a,50,100))
    def test_real_map_frames_reject_incorrect_zoom(self):
        camera=json.loads((LAB/'validation/visible-road-source-camera.json').read_text(encoding='utf8'))
        frames=LAB/'validation/calibration-20261129-201756'
        self.assertTrue(geometry_check(frames/'base.png',frames/'east.png',*camera['sample_gps'][:2],camera))
        wrong=dict(camera);wrong['pixels_per_meter_matrix']=(np.asarray(camera['pixels_per_meter_matrix'])*1.6).tolist()
        with self.assertRaisesRegex(ValueError,'scale/rotation'):geometry_check(frames/'base.png',frames/'east.png',*camera['sample_gps'][:2],wrong)
    def test_worker_stops_after_close(self):
        event=threading.Event();calls=[]
        class Device:
            def shake(self):calls.append(1);event.set()
        class Log:
            def emit(self,*a,**kw):pass
        worker=Shakes(Device(),60,Log());worker.start();self.assertTrue(event.wait(1));worker.close()
        self.assertFalse(worker.thread.is_alive());self.assertEqual(len(calls),1)
    def test_worker_command_failure_is_reported(self):
        class Device:
            def shake(self):raise RuntimeError('simulated transport failure')
        class Log:
            def emit(self,*a,**kw):pass
        worker=Shakes(Device(),60,Log());worker.start();worker.thread.join(1);worker.close()
        self.assertIsInstance(worker.error,RuntimeError)
        self.assertFalse(worker.thread.is_alive())

if __name__=='__main__':unittest.main(verbosity=2)

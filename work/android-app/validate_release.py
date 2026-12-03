"""Run campus tests and fixture-independent 1.3.4 regression checks offline."""
import json,sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).parent))
import validate_campuses as new
import validate_app as old
ROOT=Path(__file__).resolve().parents[2]
UNAVAILABLE_IMAGE_TESTS={
 'test_current_failure_crop_and_new_west_one_frame','test_recorded_new_field_three_is_read_as_official_unlearned_point',
 'test_paused_map_calibration_replays_real_geometry_and_restores_gps','test_live_preparation_samples_pass_independent_geometry_check',
 'test_failed_independent_probe_restores_original_gps','test_clipped_target_window_is_not_guessed',
 'test_unreadable_target_window_prevents_false_completion','test_complete_information_window_is_read_when_pin_is_missing',
 'test_viewport_recovery_reads_live_captured_target_without_gps_changes','test_recorded_real_frames_identify_all_five_and_completed_map'}
def main():
 (ROOT/'outputs').mkdir(exist_ok=True);(ROOT/'temp').mkdir(exist_ok=True)
 loader=unittest.TestLoader()
 names=[n for n in loader.getTestCaseNames(old.AppTests) if n not in UNAVAILABLE_IMAGE_TESTS]
 suite=unittest.TestSuite([loader.loadTestsFromModule(new),*(old.AppTests(n) for n in names)])
 with (ROOT/'outputs/validation-v1.3.7.txt').open('w',encoding='utf8') as log:
  result=unittest.TextTestRunner(stream=log,verbosity=2).run(suite)
  report={'executed':result.testsRun,'failures':len(result.failures),'errors':len(result.errors),'skipped':len(result.skipped),'unavailable_historical_image_tests':sorted(UNAVAILABLE_IMAGE_TESTS),'live_run_performed':False}
  (ROOT/'outputs/validation-v1.3.7.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf8')
 print(json.dumps(report,ensure_ascii=False))
 for test,trace in result.failures+result.errors:print(test,trace)
 return 0 if result.wasSuccessful() else 1
if __name__=='__main__':sys.exit(main())

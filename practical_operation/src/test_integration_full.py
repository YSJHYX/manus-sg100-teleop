"""Full SDK/mock regression, sharing the current controller/config fixtures."""
import concurrent.futures,json
from test_integration import run,ROOT

if __name__=='__main__':
    cases=['success','delayed','preview','missing_neutral','direct_mode7','direct_fault','pause_fail','resume_fail','input_lost','feedback_lost','mode_lost','current','current_j1','short_current','nan_feedback','outside','stop_refused','interrupt','config_mismatch','ik_outside','old_protocol','stale_skeleton']
    results=[]
    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
        for result in pool.map(run,cases):
            results.append(result);print(result,flush=True)
    (ROOT/'test_output/full_sdk_validation.json').write_text(json.dumps(results,indent=2)+'\n')

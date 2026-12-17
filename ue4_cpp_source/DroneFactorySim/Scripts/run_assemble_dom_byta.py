import shutil
import sys
from pathlib import Path

HERE = Path(r"c:\Users\123\Desktop\Наталья проф\airsim_sim")
sys.path.insert(0, str(HERE))
from ue4_editor_bridge import run_in_live_editor

dst = Path(r"D:\AirSim_UE4\Projects\DroneFactorySim\Scripts\ue4_assemble_destructible_dom_byta.py")
shutil.copy2(HERE / "ue4_assemble_destructible_dom_byta.py", dst)

cmd = "exec(open('D:/AirSim_UE4/Projects/DroneFactorySim/Scripts/ue4_assemble_destructible_dom_byta.py', encoding='utf-8-sig').read())"
res = run_in_live_editor(cmd, timeout_s=180.0)
print("Success:", res.get("success"), "Result:", res.get("result"))
for out in res.get("output", []):
    print(out.get("output", "").strip())

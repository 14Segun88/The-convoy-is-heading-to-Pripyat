
import sys
for _p in ('c:/Users/123/Desktop/Наталья проф/pripyat_defense', 'c:/Users/123/Desktop/Наталья проф/airsim_sim'):
    if _p not in sys.path:
        sys.path.insert(0, _p)
import importlib, ue4_build_arch_breach
importlib.reload(ue4_build_arch_breach)
ue4_build_arch_breach.build_arch_breach()

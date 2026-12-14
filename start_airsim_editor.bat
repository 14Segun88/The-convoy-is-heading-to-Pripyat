@echo off
set "UE_SDKS_ROOT=D:\AirSim_UE4\AutoSDK"
set "UE-LocalDataCachePath=D:\AirSim_UE4\DerivedDataCache"
set "UE-SharedDataCachePath=D:\AirSim_UE4\DerivedDataCache"
echo Starting Unreal Engine 4.27.2 Editor (DroneFactorySim - Pripyat + Factory + Harbor)...
start "" "D:\AirSim_UE4\EpicGames\UE_4.27\Engine\Binaries\Win64\UE4Editor.exe" "D:\AirSim_UE4\Projects\DroneFactorySim\DroneFactorySim.uproject" -nop4

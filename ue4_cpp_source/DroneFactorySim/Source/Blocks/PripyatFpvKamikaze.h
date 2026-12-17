#pragma once

#include "CoreMinimal.h"
#include "PripyatP6Types.h"
#include "PripyatMothershipPPO.h"

class APripyatP6CombatManager;
class AStaticMeshActor;
class UAudioComponent;
class USoundAttenuation;

struct FFpvAcroQuadState
{
	FVector PosCm = FVector::ZeroVector;
	FVector VelMps = FVector::ZeroVector;
	FVector Fwd = FVector(1.f, 0.f, 0.f);
	FVector Right = FVector(0.f, 1.f, 0.f);
	FVector Up = FVector(0.f, 0.f, 1.f);

	float PitchDps = 0.f;
	float RollDps = 0.f;
	float YawDps = 0.f;
	float FlightT = 0.f;
	float LastThrottle = 0.46f;
	float LastRollDeg = 0.f;
	float LastPitchDeg = -12.f;

	float MaxThrustAccel = 38.f;
	float GravityMps2 = 9.81f;
	float LinearDrag = 0.11f;
	float QuadDrag = 0.0085f;
	float MaxPitchDps = 180.f;
	float MaxRollDps = 220.f;
	float MaxYawDps = 160.f;
	float RateTauS = 0.038f;
	float CamTiltDeg = 20.f;

	void InitPose(const FVector& InPosCm, float YawDeg, float PitchDeg, float InitSpeedMps);
	float SpeedMps() const { return VelMps.Size(); }
	FRotator ToUE4Rotator();
	void GetCameraPose(FVector& OutCamPosCm, FRotator& OutCamRot, FVector& OutCamFwd, FVector& OutCamRight, FVector& OutCamUp) const;
	void Step(float Dt, float Throttle, float PitchRate, float RollRate, float YawRate, float JamNorm = 0.f);

	static void BasisFromRPY(float RollDeg, float PitchDeg, float YawDeg, FVector& OutFwd, FVector& OutRight, FVector& OutUp);
	static FRotator BasisToRPY(const FVector& Fwd, const FVector& Right, const FVector& Up);
	static FVector RotAxis(const FVector& V, const FVector& Axis, float AngleRad);
};

class FUe4ImuAcroGuidance
{
public:
	bool bHasPrevLos = false;
	FVector PrevLos = FVector(1.f, 0.f, 0.f);

	void ResetLos() { bHasPrevLos = false; }
	static bool ProjectWorldToCam(const FVector& PtCm, const FVector& CamPosCm, const FVector& CamFwd, const FVector& CamRight, const FVector& CamUp, float VFovDeg, float Aspect, FVector2D& OutErr, float& OutDistM);
	static FVector RayFromCamErr(float Ex, float Ey, const FVector& CamFwd, const FVector& CamRight, const FVector& CamUp, float VFovDeg, float Aspect);
	void ComputeControls(const FFpvAcroQuadState& Quad, float Dt, const FVector& TargetWpCm, bool bHasOptErr, FVector2D OptErrXY, float CruiseMps, bool bTerminal, float& OutThrottle, float& OutPitchCmd, float& OutRollCmd, float& OutYawCmd);
};

enum class EHunterFpvPhase : uint8
{
	None = 0,
	TransitToSector = 1,
	OutdoorSearch = 2,
	BuildingSearch = 3,
	PortalEntry = 4,
	TerminalAttack = 5
};

struct FActiveFpvDrone
{
	int32 Id = 0;
	int32 SlotIdx = 0;
	int32 PoolIdx = -1;
	float BasePitch = 1.0f;
	TWeakObjectPtr<AStaticMeshActor> Actor;
	FFpvAcroQuadState Quad;
	FUe4ImuAcroGuidance Guidance;

	float HP = 26.f;
	float Age = 0.f;
	float DetachDur = 0.45f;
	bool bTerminal = false;
	bool bDiveSfxPlayed = false;
	bool bManualAcro = false;
	bool bPlayerLaunched = false;
	FString AttackerRu;

	int32 TargetUnitId = -1;
	bool bTargetPlayer = false;
	FString TargetCls;
	FString TargetLabelRu;
	FString TargetBKey;
	FString TargetSurface;
	FVector2D TargetWinNorm = FVector2D(1.f, 0.f);
	FVector TargetWorldLoc = FVector::ZeroVector;
	float CruiseAglCm = 5200.f;
	bool bPassedWinApproach = false;
	float RSSI = 1.0f;
	float TrailAcc = 0.f;

	// Dedicated Player-Hunter search state (outdoor & indoor)
	bool bIsPlayerHunter = false;
	int32 HunterSlot = 0;
	EHunterFpvPhase HunterPhase = EHunterFpvPhase::None;
	FVector SearchAnchorLoc = FVector::ZeroVector;
	FVector HunterActiveWp = FVector::ZeroVector;
	float HunterPhaseTime = 0.f;
	float HunterSeekerTimer = 0.f;
	float HunterOrbitAngleRad = 0.f;
	FString HunterSearchBKey;
	TArray<FP6HunterPortal> HunterPortals;
	int32 HunterPortalIdx = 0;
	int32 HunterPortalStage = 0; // 0=Outside, 1=Threshold, 2=InsideRoom, 3=ExitBack
	int32 HunterPortalsChecked = 0;
	bool bHunterCountedOutdoorSearch = false;
	bool bHunterCountedBuildingSearch = false;
	bool bHunterCountedIndoorEntry = false;
	bool bHunterCountedVisualLock = false;
	bool bHunterHasVisualLock = false;
	bool bHunterCheckedOutdoorAnchor = false;
	float HunterOutdoorAnchorDwellT = 0.f;

	// Native Multi-Floor HunterPPO state
	int32 HunterCurFloor = 1;
	int32 HunterMaxFloors = 9;
	int32 HunterStairwellIdx = 0;
	int32 HunterNumStairwells = 1;
	int32 HunterGoalFloor = 0;
	uint8 HunterStairStage = 0;
	float HunterIndoorStuckT = 0.f;
	FVector HunterStuckRefPos = FVector::ZeroVector;
	float HunterPpoTimer = 0.5f;
	int32 HunterNavAct = 0;
	int32 HunterFlightAct = 1;
	float HunterPpoVal = 0.f;
	uint32 HunterRoomsMask = 0;
	uint32 HunterVisitedFloorsMask = 0;
	uint8 HunterVisitedSwMask = 0;
	bool bHunterIndoors = false;
	bool bHunterStairClimbing = false;
	int32 HunterStairTargetFloor = 1;
	int32 HunterRoomTargetIdx = 0;
	float HunterLastSeenAgeS = 0.f;
	float HunterCachedAAExp = 0.f;
	FVector HunterIndoorPos = FVector::ZeroVector;
	FString HunterLastDecisionRu;
};

struct FP6IndoorArchetypeTemplate
{
	int32 NumStairwells = 1;
	TArray<float> StairwellXNorm;
	float LandingYNorm = 0.70f;
	float InterLandingYNorm = -0.30f;
	float DoorwayDxCm[2] = {-225.f, 225.f};
	float RoomDepthDxCm[2] = {-360.f, 360.f};
	float DoorwayDyCm = -120.f;
	int32 TypicalFloors = 9;
};

class BLOCKS_API FHunterPPOPolicy
{
public:
	bool LoadFromDisk(FString& OutResolvedPath);
	bool IsLoaded() const { return bLoaded; }
	void Infer(const TArray<float>& Obs, float Temp, int32& OutNavIdx, int32& OutFlightIdx, float& OutValue) const;
	const TArray<FString>& GetNavNamesRu() const { return NavNamesRu; }
	const TArray<FString>& GetFlightNamesRu() const { return FlightNamesRu; }

private:
	bool bLoaded = false;
	int32 ObsDim = 22;
	TArray<FPpoDenseLayer> Layers;
	FPpoDenseLayer HeadNav;
	FPpoDenseLayer HeadFlight;
	FPpoDenseLayer HeadValue;
	TArray<FString> NavNamesRu;
	TArray<FString> FlightNamesRu;

	static bool ParseDenseLayer(const TSharedPtr<class FJsonObject>& Obj, FPpoDenseLayer& OutLayer, bool bDefaultTanh);
	static void ForwardDense(const FPpoDenseLayer& L, const TArray<float>& In, TArray<float>& Out);
	static int32 SampleOrArgmax(const TArray<float>& Logits, float Temp);
};

class BLOCKS_API FP6FpvSwarmSystem
{
public:
	void Init(APripyatP6CombatManager* InMgr);
	void Reset();
	void Tick(float Dt, bool bGogglesActive);

	int32 LaunchSalvo(const TArray<FP6LockedTarget>& Targets, const FString& AttackerRu, bool bPlayerLaunched);
	int32 LaunchPlayerHunters(const TArray<int32>& HunterSlots, const FVector& SearchOrigin, bool bDirectVisual);
	void ClearWaveHuntersAndRefillForTest();
	bool EnterGoggles(bool bAllowAutoLaunch, EP6CameraMode ReturnMode);
	void ExitGoggles(bool bPlayStatic);
	void StepGogglesInput(float Dt, float FwdIn, float RightIn, float MouseDx, float MouseDy, bool bAutoLevelRmb);
	void StepPausedGogglesInput(float FwdIn, float RightIn, float UpIn, bool bBoost, float MouseDx, float MouseDy);
	void TickPausedGoggles(float Dt);
	void ToggleManualAcro();

	bool CheckRayHit(const FVector& Start, const FVector& End, FVector& OutHitLoc, int32& OutDroneIdx) const;
	void ApplyDamageToDrone(int32 DroneIdx, float Dmg, bool bFromPlayer, const FString& AttackerRu, const FString& WeaponTag);
	void CycleGogglesTarget(int32 Dir);
	void StopAllDroneAudio();
	int32 GetActiveAudioVoiceCount() const;

	// Queries
	bool IsGogglesActive() const { return GogglesDroneId >= 0 || StaticOutTimer > 0.f; }
	bool HasLiveGogglesDrone() const { return GogglesDroneId >= 0; }
	bool IsManualAcro() const;
	float GetStaticOutLeft() const { return StaticOutTimer; }
	EP6CameraMode GetReturnMode() const { return ReturnModeAfterGoggles; }
	void GetGogglesCameraPose(FVector& OutLoc, FRotator& OutRot, float& OutFovDeg) const;
	FString GetGogglesHudLineRu() const;
	float GetGogglesSpeedMps() const;
	float GetGogglesRssi() const;
	void GetGogglesAttitudeDeg(float& OutPitch, float& OutRoll) const;
	FVector GetGogglesTargetScreenNorm() const;

	bool IsSlotLoaded(int32 SlotIdx) const { return (SlotIdx >= 0 && SlotIdx < 12) ? SlotLoaded[SlotIdx] : false; }
	int32 GetAmmo() const { return Ammo; }
	int32 GetMaxAmmo() const { return 12; }
	int32 GetActiveDroneCount() const { return Drones.Num(); }
	float GetLaunchCooldown() const { return LaunchCooldown; }
	void SetReloadSpeedMul(float M) { ReloadSpeedMul = FMath::Max(0.2f, M); }
	bool HasActiveDroneTargetingUnit(int32 UnitId) const;
	bool HasThreatNearPoint(const FVector& Pt, float RadiusCm, float& OutNearestDistM) const;
	int32 GetActivePlayerHunterCount() const;
	void GetMissingPlayerHunterSlots(int32 Quota, TArray<int32>& OutMissingSlots) const;
	bool GetNearestPlayerHunterStatus(const FVector& PlayerLoc, float& OutNearestDistM, FString& OutPhaseRu) const;
	void SharePlayerFixAcrossHunters(const FVector& ConfirmedPlayerLoc);
	const TArray<FActiveFpvDrone>& GetActiveDrones() const { return Drones; }

	// Cumulative match counters (preserved across Mothership respawns)
	int32 GetTotalLaunched() const { return TotalLaunched; }
	int32 GetTotalKills() const { return TotalFpvKills; }
	int32 GetTotalLostToAA() const { return TotalLostToAA; }
	int32 GetPlayerShotDownCount() const { return TotalShotByPlayer; }
	int32 GetTotalHuntersLaunched() const { return TotalHuntersLaunched; }
	int32 GetTotalHunterOutdoorSearches() const { return TotalHunterOutdoorSearches; }
	int32 GetTotalHunterBuildingSearches() const { return TotalHunterBuildingSearches; }
	int32 GetTotalHunterIndoorEntries() const { return TotalHunterIndoorEntries; }
	int32 GetTotalHunterVisualLocks() const { return TotalHunterVisualLocks; }
	int32 GetTotalHunterHitsOnPlayer() const { return TotalHunterHitsOnPlayer; }
	int32 GetTotalHunterLostToBotAA() const { return TotalHunterLostToBotAA; }
	int32 GetTotalHunterShotByPlayer() const { return TotalHunterShotByPlayer; }
	int32 GetTotalHunterStairTransitions() const { return TotalHunterStairTransitions; }
	int32 GetTotalHunterRoomsChecked() const { return TotalHunterRoomsChecked; }
	bool IsHunterPpoLoaded() const { return HunterPolicy.IsLoaded(); }
	FString GetActiveHunterDecisionSummaryRu() const;
	void ComputeHunterStairwellPoints(const FString& BKey, int32 SwIdx, int32 FloorIdx, FVector& OutEntrance, FVector& OutLanding, FVector& OutInter, FVector& OutRoomL, FVector& OutRoomR) const;
	void IncrementFpvKills(int32 AddKills) { TotalFpvKills += AddKills; }

private:
	APripyatP6CombatManager* Mgr = nullptr;
	TArray<TWeakObjectPtr<AStaticMeshActor>> PoolFlightActors;
	TArray<TWeakObjectPtr<UAudioComponent>> PoolFlightAudioComps;
	USoundAttenuation* FpvDrone3DAttenuation = nullptr;
	TArray<TWeakObjectPtr<AActor>> FoliageIgnoreActors;
	int32 FlightCursor = 0;

	bool SlotLoaded[12];
	int32 Ammo = 12;
	float ReloadTimer = 0.f;
	float ReloadSpeedMul = 1.f;
	float LaunchCooldown = 0.f;
	int32 DroneIdSeq = 0;

	TArray<FActiveFpvDrone> Drones;
	int32 GogglesDroneId = -1;
	EP6CameraMode ReturnModeAfterGoggles = EP6CameraMode::ReconMothership;
	float StaticOutTimer = 0.f;

	// Goggles manual input buffer for current frame
	bool bHaveGogglesInput = false;
	float InThrottle = 0.5f;
	float InPitchCmd = 0.f;
	float InRollCmd = 0.f;
	float InYawCmd = 0.f;

	// Paused inspection free-flight state for [3] FPV Goggles (indestructible, zero AA)
	float PausedFwd = 0.f;
	float PausedRight = 0.f;
	float PausedUp = 0.f;
	float PausedMouseDx = 0.f;
	float PausedMouseDy = 0.f;
	bool bPausedBoost = false;
	float PausedExploreYawDeg = 0.f;
	float PausedExplorePitchDeg = 0.f;
	bool bPausedPoseInit = false;

	// Cumulative stats
	int32 TotalLaunched = 0;
	int32 TotalFpvKills = 0;
	int32 TotalLostToAA = 0;
	int32 TotalShotByPlayer = 0;
	int32 TotalHuntersLaunched = 0;
	int32 TotalHunterOutdoorSearches = 0;
	int32 TotalHunterBuildingSearches = 0;
	int32 TotalHunterIndoorEntries = 0;
	int32 TotalHunterVisualLocks = 0;
	int32 TotalHunterHitsOnPlayer = 0;
	int32 TotalHunterLostToBotAA = 0;
	int32 TotalHunterShotByPlayer = 0;
	int32 TotalHunterStairTransitions = 0;
	int32 TotalHunterRoomsChecked = 0;

	FHunterPPOPolicy HunterPolicy;
	TMap<FString, FP6IndoorArchetypeTemplate> IndoorTemplates;

	void LoadIndoorNavGraph();

	FActiveFpvDrone* FindGogglesDrone();
	const FActiveFpvDrone* FindGogglesDrone() const;
	void DetonateDrone(FActiveFpvDrone& D, const FVector& HitLoc, const FVector& HitNorm, class UPrimitiveComponent* HitComp, AActor* HitAct);
	void RetargetOrAdvance(FActiveFpvDrone& D);
	void StepHunterDroneAI(FActiveFpvDrone& D, float Dt, UWorld* W, const FCollisionQueryParams& QP, FVector& OutWp, float& OutCruiseMps);
};

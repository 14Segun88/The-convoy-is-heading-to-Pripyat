#pragma once

#include "CoreMinimal.h"
#include "PripyatP6Types.h"

class APripyatP6CombatManager;
class AStaticMeshActor;
class APlayerController;

struct FPpoDenseLayer
{
	int32 OutDim = 0;
	int32 InDim = 0;
	TArray<float> Weights; // Row-major [OutDim * InDim]
	TArray<float> Biases;  // [OutDim]
	bool bTanh = false;
};

class BLOCKS_API FMothershipPPOPolicy
{
public:
	bool LoadFromDisk(FString& OutResolvedPath);
	bool IsLoaded() const { return bLoaded; }
	void Infer(const TArray<float>& Obs, float Temp, int32& OutMoveIdx, int32& OutStrikeIdx, float& OutValue) const;

	const TArray<FString>& GetMoveNamesRu() const { return MoveNamesRu; }
	const TArray<FString>& GetStrikeNamesRu() const { return StrikeNamesRu; }

private:
	bool bLoaded = false;
	int32 ObsDim = 20;
	TArray<FPpoDenseLayer> Layers;
	FPpoDenseLayer HeadMove;
	FPpoDenseLayer HeadStrike;
	FPpoDenseLayer HeadValue;
	TArray<FString> MoveNamesRu;
	TArray<FString> StrikeNamesRu;

	static bool ParseDenseLayer(const TSharedPtr<class FJsonObject>& Obj, FPpoDenseLayer& OutLayer, bool bDefaultTanh);
	static void ForwardDense(const FPpoDenseLayer& L, const TArray<float>& In, TArray<float>& Out);
	static int32 SampleOrArgmax(const TArray<float>& Logits, float Temp);
};

struct FP6LockedTarget
{
	int32 UnitId = -1;
	bool bIsPlayer = false;
	FString Cls;
	FString LabelRu;
	FString BKey;
	FString Surface;
	FVector Loc = FVector::ZeroVector;
	float SeenTime = 0.f;
	float Conf = 0.9f;
	FVector2D WinNorm = FVector2D(1.f, 0.f);
};

class BLOCKS_API FP6MothershipSystem
{
public:
	void Init(APripyatP6CombatManager* InMgr);
	void Reset();
	void Tick(float Dt, EP6CameraMode CamMode, bool bPlayerControlledView);

	// Player recon controls & view
	void ApplyPlayerFlightInput(float Dt, float FwdIn, float RightIn, float UpIn, bool bTurbo, float YawDeltaDeg, float PitchDeltaDeg);
	void AdjustZoom(int32 StepDir);
	void ToggleThermalFLIR();
	void CallPlayerArtilleryAtCrosshair(const APlayerController* PC);
	int32 LaunchPlayerFpvSalvo(const APlayerController* PC);
	void ToggleBotMode();

	// Combat / interaction queries
	bool IsDeployed() const { return bDeployed && DownedRespawnTimer <= 0.f; }
	bool IsDowned() const { return DownedRespawnTimer > 0.f; }
	bool IsBotControlled() const { return bBotControlled; }
	bool IsThermalFLIR() const { return bThermalFLIR; }
	bool IsVisuallyLocked() const { return bVisLocked; }
	bool IsUnderFire() const { return UnderFireTimer > 0.f; }
	bool IsP6DistrictInView() const { return bP6DistrictLocked; }

	FVector GetWorldLoc() const { return Loc; }
	FVector GetVelocityCmS() const { return VelCmS; }
	FRotator GetBodyRot() const { return FRotator(0.f, BodyYawDeg, 0.f); }
	FRotator GetGimbalRot() const { return FRotator(GimbalPitchDeg, GimbalYawDeg, 0.f); }
	float GetCurFOV() const;
	float GetCurZoom() const { return CurZoom; }
	float GetHP() const { return HP; }
	float GetMaxHP() const { return MaxHP; }
	float GetDownedRespawnLeft() const { return DownedRespawnTimer; }
	float GetMinBotDistM() const { return LastMinBotDistM; }
	FString GetBotStateRu() const { return BotStateRu; }
	FString GetMoveDecisionRu() const { return PpoMoveRu; }
	FString GetStrikeDecisionRu() const { return PpoStrikeRu; }
	float GetPpoValue() const { return PpoValue; }
	bool IsPpoLoaded() const { return Policy.IsLoaded(); }
	const TArray<FP6LockedTarget>& GetLockedTargets() const { return LockedTargets; }
	const TArray<FP6OpticalBox>& GetOpticalBoxes() const { return OpticalBoxes; }
	int32 GetTimesShotDown() const { return TimesShotDown; }
	int32 GetArtyStrikesCalled() const { return ArtyStrikesCalled; }
	int32 GetFpvSalvosLaunched() const { return FpvSalvosLaunched; }
	float GetRetreatStealthS() const { return RetreatStealthS; }
	FString GetAlertBannerRu() const { return (AlertTimerLeft > 0.f) ? AlertBannerRu : FString(); }

	// Hit detection & damage
	bool CheckRayHit(const FVector& Start, const FVector& End, FVector& OutHitLoc) const;
	void ApplyDamage(float Dmg, bool bFromPlayer, const FString& AttackerRu, const FString& WeaponTag);

	// Sync docked FPV hardpoints (0..11)
	void SetHardpointVisible(int32 SlotIdx, bool bVisible);
	FVector GetHardpointWorldLoc(int32 SlotIdx) const;
	FVector GetForwardVector2D() const;

	// Verification & Recon camera helpers
	void ForceMoveToStandoff(float DistM);
	bool ForceAttackCycle(bool bIncludePlayer);
	int32 LaunchStandardBotSalvoForTest(int32 Count);
	void UpdateOpticalDetectionsForVerify(int32 ResX, int32 ResY);
	void AimGimbalAtP6Center();
	void AimGimbalAtWorldPoint(const FVector& TargetWorldPt);
	void SetZoomImmediate(float NewZoom);
	void SetPoseForReconCapture(const FVector& NewLoc, const FVector& LookAtPt, float NewZoom);
	bool IsPlayerLockedByBot() const;
	bool GetPlayerSensorStatus(float& OutDistM, float& OutLimitM, bool& bOutHasLOS, bool& bOutCrouching, bool& bOutAiLocked) const;
	int32 GetPlayerSpottedCount() const { return PlayerSpottedCount; }
	float GetPlayerVisibleTotalS() const { return PlayerVisibleTotalS; }
	bool IsPlayerInSightNow() const { return bPlayerInSightNow; }
	bool HasKnownPlayerArea() const { return bHasLastKnownPlayerLoc; }
	FVector GetLastKnownPlayerLoc() const { return LastKnownPlayerLoc; }
	const TArray<FP6PlayerSightingRecord>& GetPlayerSightingHistory() const { return PlayerSightingHistory; }
	void NotifyPlayerAcousticCue(const FVector& CueWorldLoc);
	void SetReconCamActive(bool bActive);
	void StopDroneAudio();
	bool IsDroneAudioPlaying() const;
	void TickPausedReconView(float Dt, EP6CameraMode CamMode);
	bool IsShowingOpticalBoxes() const { return bShowOpticalBoxes; }
	void ToggleShowOpticalBoxes() { bShowOpticalBoxes = !bShowOpticalBoxes; }

private:
	APripyatP6CombatManager* Mgr = nullptr;
	FMothershipPPOPolicy Policy;

	TWeakObjectPtr<AStaticMeshActor> CarrierActor;
	TWeakObjectPtr<class UAudioComponent> CarrierAudioComp;
	class USoundAttenuation* Carrier3DAttenuation = nullptr;
	TArray<TWeakObjectPtr<AStaticMeshActor>> DockedFpvActors;

	bool bBotControlled = true;
	bool bDeployed = true;
	bool bThermalFLIR = false;
	bool bP6DistrictLocked = false;
	bool bVisLocked = false;
	bool bReconCamActive = false;
	bool bShowOpticalBoxes = true;

	FVector Loc = FVector::ZeroVector;
	FVector VelCmS = FVector::ZeroVector;
	float BodyYawDeg = 125.f;
	float GimbalYawDeg = 125.f;
	float GimbalPitchDeg = -22.f;
	float CurZoom = 1.0f;
	float TargetZoom = 1.0f;

	float HP = 260.f;
	float MaxHP = 260.f;
	float UnderFireTimer = 0.f;
	float DownedRespawnTimer = 0.f;

	// PPO runtime state
	float BotTime = 0.f;
	float OrbitAngRad = 1.57f;
	float OrbitRadiusCm = 70800.f;
	float OrbitDir = 1.f;
	float TargetAglM = 142.f;
	float PpoTimer = 0.f;
	float SensorTimer = 0.f;
	float NextArtyTime = 2.0f;
	float NextFpvTime = 3.5f;
	float NextReconDipTime = 14.f;
	float ReconDipLeft = 0.f;
	int32 PpoMoveIdx = 1;
	int32 PpoStrikeIdx = 5;
	float PpoValue = 0.f;
	FString PpoMoveRu = TEXT("СТАНДОФФ 705м");
	FString PpoStrikeRu = TEXT("УДАР Д-30 + РОЙ FPV");
	FString BotStateRu = TEXT("PPO: СТАНДОФФ");
	float LastMinBotDistM = 700.f;

	// Telemetry
	int32 TimesShotDown = 0;
	int32 ArtyStrikesCalled = 0;
	int32 FpvSalvosLaunched = 0;
	float RetreatStealthS = 0.f;
	FString AlertBannerRu;
	float AlertTimerLeft = 0.f;

	// Caches & target locks
	FVector2D CachedAnchorXY = FVector2D::ZeroVector;
	int32 BotFrameIdx = 0;
	int32 SensorCursor = 0;
	TArray<FP6LockedTarget> LockedTargets;
	TArray<FP6OpticalBox> OpticalBoxes;

	// Player sighting tracking & dedicated 3-hunter dispatch
	int32 PlayerSpottedCount = 0;
	float PlayerVisibleTotalS = 0.f;
	bool bPlayerInSightNow = false;
	bool bPlayerSightingEpisodeOpen = false;
	float PlayerLostSightTimer = 99.f;
	float PlayerSightingProbeTimer = 0.f;
	FVector LastKnownPlayerLoc = FVector::ZeroVector;
	FVector PrevTrackedPlayerLoc = FVector::ZeroVector;
	FVector LastKnownPlayerVel = FVector::ZeroVector;
	bool bHasLastKnownPlayerLoc = false;
	float LastPlayerSeenBotTime = -100.f;
	float NextHunterDispatchTime = 8.0f;
	int32 HunterSearchSectorCursor = 0;
	TArray<FP6PlayerSightingRecord> PlayerSightingHistory;

	void UpdatePlayerSightingState(float Dt);
	void TryDispatchPlayerHunters();

	static FVector GetP6BaseCenterOffset(const APripyatP6CombatManager* InMgr);
	void ComputeSpawnPose(FVector& OutLoc, float& OutYawDeg, float DistM) const;
	void SyncCarrierAndRackTransforms();
	void BuildPpoObs(TArray<float>& OutObs, float MinDistM) const;
	void StepBotOrbit(float Dt);
	void ScanBotSensor(int32 MaxTraces);
	bool TryCallBotArtillery(bool bPreferAA);
	bool TryLaunchBotFpv(bool bPreferAA, int32 WantMax, int32 MinBatch = 5);
	void UpdateOpticalDetections(int32 ResX, int32 ResY);
	static bool ProjectWorldToScreenNorm(const FVector& Pt, const FVector& CamLoc, const FRotator& CamRot, float FovDeg, float Aspect, FVector2D& OutUV);
};

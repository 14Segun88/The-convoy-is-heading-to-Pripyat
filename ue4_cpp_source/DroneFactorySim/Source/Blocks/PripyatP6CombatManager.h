#pragma once

#include "CoreMinimal.h"
#include "GameFramework/Actor.h"
#include "PripyatP6Types.h"
#include "PripyatMothershipPPO.h"
#include "PripyatFpvKamikaze.h"
#include "PripyatALifeDefense.h"
#include "PripyatP6CombatManager.generated.h"

class AStaticMeshActor;
class ASkeletalMeshActor;
class ADecalActor;
class APointLight;
class AEmitter;
class UStaticMeshComponent;
class UMaterialInterface;
class UMaterialInstanceDynamic;
class UTexture2D;
class USoundBase;
class UAudioComponent;
class UExponentialHeightFogComponent;
class USkyLightComponent;
class UDirectionalLightComponent;
class USceneComponent;
class UHierarchicalInstancedStaticMeshComponent;
class UMaterial;
class UMaterialExpression;
class APripyatSoldierPawn;

UCLASS()
class BLOCKS_API APripyatOvergrowthActor : public AActor
{
	GENERATED_BODY()

public:
	APripyatOvergrowthActor();

	UFUNCTION(BlueprintCallable, Category="Overgrowth")
	static void ConnectMaterialWPO(UMaterial* Mat, UMaterialExpression* Expr);

	UFUNCTION(BlueprintCallable, Category="Overgrowth")
	static void EnableMaterialInstancedUsage(UMaterial* Mat);

	UPROPERTY(VisibleAnywhere, BlueprintReadOnly, Category="Overgrowth")
	USceneComponent* SceneRoot;

	UPROPERTY(VisibleAnywhere, BlueprintReadOnly, Category="Overgrowth")
	UHierarchicalInstancedStaticMeshComponent* BirchHISM;

	UPROPERTY(VisibleAnywhere, BlueprintReadOnly, Category="Overgrowth")
	UHierarchicalInstancedStaticMeshComponent* PineHISM;

	UPROPERTY(VisibleAnywhere, BlueprintReadOnly, Category="Overgrowth")
	UHierarchicalInstancedStaticMeshComponent* ShrubSpringHISM;

	UPROPERTY(VisibleAnywhere, BlueprintReadOnly, Category="Overgrowth")
	UHierarchicalInstancedStaticMeshComponent* ShrubOchreHISM;

	UPROPERTY(VisibleAnywhere, BlueprintReadOnly, Category="Overgrowth")
	UHierarchicalInstancedStaticMeshComponent* GrassHISM;
};

UCLASS()
class BLOCKS_API APripyatP6CombatManager : public AActor
{
	GENERATED_BODY()

public:
	APripyatP6CombatManager();

	virtual void BeginPlay() override;
	virtual void EndPlay(const EEndPlayReason::Type EndPlayReason) override;
	virtual void Tick(float DeltaTime) override;

	bool ReloadConfigHot();
	void RegisterPlayerPawn(APripyatSoldierPawn* InPawn);

	// Combat & World queries
	float FastGroundZ(float WorldX, float WorldY) const;
	bool IsPointInBreach(const FVector& Pt) const;
	bool IsPointUnderRoofOrIndoors(const FVector& WorldPt, FString& OutBKey) const;
	FString FindNearestBuildingKey(const FVector& WorldPt, float MaxDistCm) const;
	void GatherBuildingEntryPortals(const FString& BKey, const FVector& NearPt, TArray<FP6HunterPortal>& OutPortals) const;
	void UncullBuildingInteriorsForKey(const FString& BKey);
	bool IsPlayerHuntTestMode() const { return bTestPlayerHuntMode || bTestHunterPpo80Mode; }
	bool IsHunterPpo80TestMode() const { return bTestHunterPpo80Mode; }
	const TArray<FP6PlayerSpawnSpot>& GetPlayerSpawns() const { return Scenario.Spawns; }
	FVector GetCityOffset() const { return Scenario.CityOffset; }

	// Player weapons & interaction
	bool RequestFireMission(const FVector& AimWorld, bool bAutoBattery);
	bool DamageGarrisonRay(const FVector& Start, const FVector& End, float Damage, const FString& WeaponTag, const FString& AttackerRu, FVector& OutHitLoc, bool& bOutKilled, bool& bOutHitUnit);
	void DetonateGP25(const FVector& ImpactLoc, const FVector& ImpactNorm, UPrimitiveComponent* HitComp, AActor* HitActor, const FVector& RayDir);
	bool TryUseNearbyCrate(const FVector& PlayerLoc, bool& bOutNearCrate, float& OutNearestDistCm);
	bool IsWholeCityPanoramaActive() const { return bWholeCityPanoramaActive; }
	int32 GetFarCityActorCount() const { return FarCityPanoramaActors.Num(); }
	bool GetNineStoryRoofSpawn(FVector& OutLoc, float& OutYawDeg) const;
	bool TryFindRoofClimbTarget(const FVector& PlayerLoc, FString& OutPromptRu, FVector& OutDestLoc, float& OutDestYawDeg) const;
	void ToggleAutoBarrage();

	// Delayed speed-of-sound audio helpers (2D stereo & 3D spatialized with LPF)
	void PlaySound2DImmediate(const FString& Key, float Vol = 0.9f, float Pitch = 1.0f);
	void ScheduleSound2D(const FString& Key, float DelaySec, float Vol = 0.9f, float Pitch = 1.0f);
	void PlaySound3DImmediate(const FString& Key, const FVector& WorldLoc, float Vol = 0.9f, float Pitch = 1.0f);
	void ScheduleSound3D(const FString& Key, const FVector& WorldLoc, float DelaySec, float Vol = 0.9f, float Pitch = 1.0f);

	// HUD Readouts
	void GetHUDCounts(int32& OutSolAlive, int32& OutSolTotal, int32& OutAAAlive, int32& OutAATotal, int32& OutStugnaAlive, float& OutDestroyedPct) const;
	float GetMatchTimerLeft() const { return MatchTimerLeftS; }
	float GetCrimsonAlpha() const { return CrimsonAlpha; }
	float GetBarrageFogAlpha() const { return BarrageFogAlpha; }
	float GetArtyCooldownLeft() const { return ArtyCooldownLeftS; }
	int32 GetNextPredictedStage() const;
	FString GetNextStageLabelRu() const;
	bool IsAutoBarrageEnabled() const { return bAutoBarrage; }
	float GetAvgFPS() const { return AvgFPS; }
	float GetLiveFPS() const { return LiveFPS; }
	float GetLiveFrameMs() const { return LiveFrameMs; }
	float GetLiveGameMs() const { return LiveGameMs; }
	const TArray<FP6KillFeedItem>& GetKillFeed() const { return KillFeed; }
	const TArray<FP6SalvoCard>& GetSalvoCards() const { return SalvoCards; }
	FString GetStatusBannerRu() const { return StatusBannerTimeLeft > 0.f ? StatusBannerRu : FString(); }
	FString GetStreakBannerRu() const { return StreakBannerTimeLeft > 0.f ? StreakBannerRu : FString(); }
	void SetStatusBanner(const FString& MsgRu, float DurationS = 2.8f);

	const FP6NativeConfig& GetConfig() const { return Config; }

	// Public telemetry accessors
	TArray<AActor*> GetAllIgnoreActorsForPlayer() const { return PlayerIgnoreActors; }
	void WriteMatchReportJson(bool bFinal);

	// Stage 2 C++ subsystems & cross-module helpers
	FP6MothershipSystem* GetMothershipSys() { return &MothershipSys; }
	const FP6MothershipSystem* GetMothershipSys() const { return &MothershipSys; }
	FP6FpvSwarmSystem* GetFpvSys() { return &FpvSys; }
	const FP6FpvSwarmSystem* GetFpvSys() const { return &FpvSys; }
	FP6InfantryALifeSystem* GetInfantrySys() { return &InfantrySys; }
	const FP6InfantryALifeSystem* GetInfantrySys() const { return &InfantrySys; }
	FP6AirDefenseSystem* GetAirDefenseSys() { return &AirDefenseSys; }
	const FP6AirDefenseSystem* GetAirDefenseSys() const { return &AirDefenseSys; }

	UWorld* GetWorldSafe() const { return GetWorld(); }
	FP6ScenarioData& GetScenarioMut() { return Scenario; }
	const FP6ScenarioData& GetScenario() const { return Scenario; }
	const TArray<AActor*>& GetWorldOnlyIgnoreActors() const { return WorldOnlyIgnoreActors; }
	void AddIgnoreActorForPlayerAndWorld(AActor* Act) { if (Act) { PlayerIgnoreActors.AddUnique(Act); WorldOnlyIgnoreActors.AddUnique(Act); } }
	float GetSimTime() const { return SimTime; }

	FVector GetPlayerWorldLoc() const;
	FVector GetActiveCameraLoc() const;
	USoundBase* FindSound(const FString& Key) const { return Sounds.FindRef(Key); }
	void KeepAssetAlive(UObject* Obj) { if (Obj) RootedAssets.AddUnique(Obj); }
	static void SetPoolActorVisible(AActor* Act, bool bVisible);
	bool IsPlayerAliveAndCrouching(bool& bOutCrouching) const;
	void IncrementPlayerMothershipKill() { ++PlayerMothershipKills; }
	void DetonateFpvWarhead(const FVector& ImpactLoc, const FVector& ImpactNorm, UPrimitiveComponent* HitComp, AActor* HitActor, const FVector& RayDir, int32 DroneId, const FString& AttackerRu);
	void NotifyExplosionHotZone(const FVector& Loc, float RadiusCm, float DurationS);
	void AddKillFeedExternal(const FString& AttackerRu, const FString& WeaponTag, const FString& BadgeRu, const FString& VictimRu, bool bFriendly, bool bIsHVT, bool bTriggerChain);
	void SpawnAirBurstVFX(const FVector& Loc, float ScaleMul = 0.65f);
	void SpawnAirSmokePuffPublic(const FVector& Loc, const FVector& Vel, float Sc0, float Sc1, float Dur) { SpawnSmokePuff(Loc, Vel, Sc0, Sc1, Dur, false); }
	void UpdateSkeletalWarmHighlight(bool bEnableWarm, bool bIncludeVehicles);

	// Indoor navigation & Dataset Capture mode (-P6DatasetCapture)
	bool IsDatasetCaptureMode() const { return bDatasetCaptureMode; }
	bool IsCaptureCombatPaused() const { return bCaptureCombatPaused; }
	bool IsCaptureOverlayActive() const { return bDatasetCaptureMode || bCaptureCombatPaused; }
	void ToggleCaptureCombatPause();
	bool IsSuppressingHudForCapture() const { return DatasetCaptureHideFrames > 0; }
	int32 GetDatasetSavedCount() const { return DatasetSavedCount; }
	const FString& GetDatasetOutDir() const { return DatasetOutDir; }
	void UncullAllComponentsForBuilding(const FString& BKey);
	FString DescribeBuildingAndFloorAt(const FVector& WorldLoc, FString& OutBKey, FString& OutBClass, int32& OutFloorIdx, bool& bOutIndoors) const;
	void RequestDatasetCaptureFrame();
	bool CycleDatasetTourBuilding(int32 Dir, FVector& OutDestLoc, float& OutDestYaw, FString& OutBannerRu);

private:
	struct FP6BldgCompRec
	{
		TWeakObjectPtr<UStaticMeshComponent> Comp;
		FVector Origin = FVector::ZeroVector;
		FVector Extent = FVector::ZeroVector;
		FString Tier;
		int32 Wing = 1;
	};

	struct FP6CompBreachState
	{
		TArray<UMaterialInstanceDynamic*> MIDs;
		int32 NextHoleSlot = 0;
		int32 NextAptSlot = 0;
	};

	struct FP6KillOBB
	{
		FString BKey;
		FVector Center = FVector::ZeroVector;
		FVector HalfExt = FVector::ZeroVector;
		float YawRad = 0.f;
	};

	struct FIncomingShell
	{
		int32 MissionId = 0;
		int32 SalvoShells = 2;
		int32 SalvoStage = 0;
		int32 Index = 0;
		float FireDelay = 0.f;
		float Elapsed = 0.f;
		float Duration = 3.2f;
		bool bTraced = false;
		bool bShotPlayed = false;
		bool bFlightPlayed = false;
		bool bWhistlePlayed = false;
		FVector NominalAim = FVector::ZeroVector;
		FVector AimTarget = FVector::ZeroVector;
		FVector GunAlong2D = FVector(1.f, 0.f, 0.f);
		FVector StartLoc = FVector::ZeroVector;
		FVector ImpactLoc = FVector::ZeroVector;
		FVector ImpactNorm = FVector(0.f, 0.f, 1.f);
		FString HitBKey;
		TWeakObjectPtr<AActor> HitActor;
		TWeakObjectPtr<UPrimitiveComponent> HitComp;
		bool bHitBuilding = false;
		TWeakObjectPtr<AStaticMeshActor> VisualActor;
		float TrailAcc = 0.f;
	};

	struct FActiveMission
	{
		int32 Id = 0;
		int32 Stage = 0;
		FString StageRu;
		int32 TotalShells = 0;
		int32 Landed = 0;
		int32 Kills = 0;
		int32 Damaged = 0;
		int32 Suppressed = 0;
		FVector AimCentroid = FVector::ZeroVector;
		TArray<float> MissListM;
		TMap<FString, int32> SectionHitCounts;
	};

	struct FActiveFlipbook
	{
		TWeakObjectPtr<AStaticMeshActor> Actor;
		TWeakObjectPtr<UMaterialInstanceDynamic> MID;
		float Delay = 0.f;
		float FrameStart = 3.f;
		float FramePow = 0.56f;
		float FlashPeak = 4.2f;
		float AlphaPeak = 0.96f;
		float Elapsed = 0.f;
		float Duration = 1.9f;
		FVector Loc = FVector::ZeroVector;
		FVector Vel = FVector::ZeroVector;
		float Scale0 = 9.f;
		float Scale1 = 23.f;
		float RollDeg = 0.f;
		int32 LastFrameInt = -1;
		bool bShown = false;
	};

	struct FActiveSmokePuff
	{
		TWeakObjectPtr<AStaticMeshActor> Actor;
		float Elapsed = 0.f;
		float Duration = 3.0f;
		FVector Loc = FVector::ZeroVector;
		FVector Vel = FVector::ZeroVector;
		float Scale0 = 5.f;
		float Scale1 = 14.f;
		float Spin = 0.f;
		float VSpin = 0.f;
		bool bIsDust = false;
		int32 LastStage = -1;
	};

	struct FActiveShard
	{
		TWeakObjectPtr<AStaticMeshActor> Actor;
		FVector Loc = FVector::ZeroVector;
		FVector Vel = FVector::ZeroVector;
		FRotator Rot = FRotator::ZeroRotator;
		FVector SpinRate = FVector::ZeroVector;
		float FloorZ = 0.f;
		int32 Bounces = 0;
		float Age = 0.f;
	};

	struct FScheduledSound
	{
		FString Key;
		float DelayLeft = 0.f;
		float Volume = 1.f;
		float Pitch = 1.f;
		bool bIs3D = false;
		FVector WorldLoc = FVector::ZeroVector;
	};

	FP6NativeConfig Config;
	FP6ScenarioData Scenario;
	TWeakObjectPtr<APripyatSoldierPawn> PlayerPawn;
	TArray<AActor*> PlayerIgnoreActors;
	TArray<AActor*> WorldOnlyIgnoreActors;

	// Baked 64x64 bilinear terrain grid
	static constexpr int32 GridN = 64;
	float GridX0 = -30000.f;
	float GridX1 = 16000.f;
	float GridY0 = 10000.f;
	float GridY1 = 44000.f;
	TArray<float> GroundGrid;

	// Atmosphere handles
	TWeakObjectPtr<UMaterialInstanceDynamic> SkyDomeMID;
	TWeakObjectPtr<UDirectionalLightComponent> SunLightComp;
	TWeakObjectPtr<USkyLightComponent> SkyLightComp;
	TWeakObjectPtr<UExponentialHeightFogComponent> FogComp;
	FLinearColor BaseSkyTint = FLinearColor(0.68f, 0.70f, 0.67f, 1.0f);
	FLinearColor BaseSunColor = FLinearColor(0.98f, 0.87f, 0.72f, 1.0f);
	FLinearColor BaseSkyColor = FLinearColor(0.58f, 0.63f, 0.68f, 1.0f);
	float BaseSkyIntensity = 1.50f;
	FLinearColor BaseFogColor = FLinearColor(0.44f, 0.46f, 0.47f, 1.0f);
	float BaseFogDensity = 0.0062f;

	float CrimsonAlpha = 0.f;
	float CrimsonTarget = 0.f;
	float CrimsonHoldLeft = 0.f;
	float BarrageFogAlpha = 0.f;
	float BarrageFogTarget = 0.f;
	float BarrageFogHoldLeft = 0.f;
	float AtmoUpdateAcc = 0.f;

	// Building breach & 3-section (West/Mid/East) collapse index
	struct FP6WideBldgGeom
	{
		FString BKey;
		FVector2D CenterXY = FVector2D::ZeroVector;
		float YawRad = 0.f;
		float MinLx = -4400.f;
		float MaxLx = 4400.f;
		float MinLy = -950.f;
		float MaxLy = 950.f;
		float GroundZ = -45.f;
		float TopWorldZ = 2900.f;
		bool bFlipWestEast = false;
	};

	struct FActiveSectionCollapse
	{
		FString BKey;
		int32 SecIdx = 0; // 0=West, 1=Mid, 2=East
		FVector SecCenterXYGround = FVector::ZeroVector;
		float YawRad = 0.f;
		float HalfLenX = 1400.f;
		float HalfDepY = 980.f;
		float GroundZ = -45.f;
		float TopWorldZ = 2900.f;
		float Elapsed = 0.f;
		float Duration = 1.65f;
		int32 DustWaveEmitted = 0;
		TWeakObjectPtr<AStaticMeshActor> RuinActor;
		FVector RuinFinalScale = FVector(1.f, 1.f, 1.f);
	};

	TMap<FString, TArray<FP6BldgCompRec>> BldgComps;
	TMap<UStaticMeshComponent*, FP6CompBreachState> CompBreachStates;
	TSet<FString> UnculledWings;
	TSet<FString> BreachedSixAptKeys;
	TArray<FP6KillOBB> SixAptKillOBBs;
	TArray<FVector4> BreachedHoles;
	int32 SixAptBreachCount = 0;
	TMap<FString, FP6WideBldgGeom> WideBldgs;
	TSet<FString> CollapsedWideSections;
	TMap<FString, TWeakObjectPtr<AStaticMeshActor>> ActiveSeamScars;
	TArray<FActiveSectionCollapse> ActiveSectionCollapses;
	int32 CollapsedSectionCount = 0;

	// Preloaded assets
	UPROPERTY() UMaterialInterface* BreachOpaqueMat = nullptr;
	UPROPERTY() UMaterialInterface* BreachMaskedMat = nullptr;
	UPROPERTY() UMaterialInterface* CloudLightFuncMat = nullptr;
	UPROPERTY() UMaterialInterface* ArtyFlipMat = nullptr;
	UPROPERTY() UTexture2D* ArtyTexA = nullptr;
	UPROPERTY() UTexture2D* ArtyTexB = nullptr;
	UPROPERTY() UTexture2D* ArtyTexC = nullptr;
	UPROPERTY() UTexture2D* ArtyTexD_Smoke = nullptr;
	UPROPERTY() UMaterialInterface* ScorchDecalMat = nullptr;
	UPROPERTY() UStaticMesh* RuinWingMesh = nullptr;
	UPROPERTY() UStaticMesh* SeamScarMesh = nullptr;
	FVector RuinMeshOrigin = FVector::ZeroVector;
	FVector RuinMeshHalfExt = FVector(2200.f, 950.f, 260.f);
	FVector ScarMeshOrigin = FVector::ZeroVector;
	FVector ScarMeshHalfExt = FVector(120.f, 920.f, 1450.f);
	UPROPERTY() TArray<UMaterialInterface*> DustStageMats;
	UPROPERTY() TArray<UMaterialInterface*> SmokeStageMats;
	UPROPERTY() TMap<FString, USoundBase*> Sounds;
	UPROPERTY() UAudioComponent* AmbienceComp = nullptr;
	UPROPERTY() class USoundAttenuation* Combat3DAttenuation = nullptr;
	UPROPERTY() class UMaterialParameterCollection* BlastWaveMPC = nullptr;
	UPROPERTY() class UHierarchicalInstancedStaticMeshComponent* FallingLeavesHISM = nullptr;
	UPROPERTY() class UHierarchicalInstancedStaticMeshComponent* GroundLeavesHISM = nullptr;
	UPROPERTY() TArray<UObject*> RootedAssets;

	// Pools
	TArray<TWeakObjectPtr<AStaticMeshActor>> PoolFlipbooks;
	UPROPERTY() TMap<AStaticMeshActor*, UMaterialInstanceDynamic*> FlipMIDs;
	int32 CursorFlipbook = 0;

	TArray<TWeakObjectPtr<AStaticMeshActor>> PoolDustQuads;
	int32 CursorDust = 0;
	TArray<TWeakObjectPtr<AStaticMeshActor>> PoolSmokeQuads;
	int32 CursorSmoke = 0;
	TArray<TWeakObjectPtr<AStaticMeshActor>> PoolShards;
	int32 CursorShard = 0;
	TArray<TWeakObjectPtr<AStaticMeshActor>> PoolShells;
	int32 CursorShell = 0;
	TArray<TWeakObjectPtr<AStaticMeshActor>> PoolGroundCraters;
	int32 CursorGroundCrater = 0;
	TArray<TWeakObjectPtr<AStaticMeshActor>> PoolBldgCraters;
	int32 CursorBldgCrater = 0;
	TArray<TWeakObjectPtr<AStaticMeshActor>> PoolArchRims;
	int32 CursorArchRim = 0;
	TArray<TWeakObjectPtr<AStaticMeshActor>> PoolSectionRuins;
	int32 CursorSectionRuin = 0;
	TArray<TWeakObjectPtr<AStaticMeshActor>> PoolSeamScars;
	int32 CursorSeamScar = 0;
	TArray<TWeakObjectPtr<ADecalActor>> PoolScorchDecals;
	int32 CursorScorch = 0;
	TWeakObjectPtr<APointLight> FlashLightActor;
	float FlashTimer = 0.f;

	// Active VFX / Audio / Shells
	TArray<FIncomingShell> ActiveShells;
	TArray<FActiveMission> ActiveMissions;
	TArray<FActiveFlipbook> ActiveFlipbooks;
	TArray<FActiveSmokePuff> ActiveSmokes;
	TArray<FActiveShard> ActiveShards;
	TArray<FScheduledSound> ScheduledSounds;

	// Artillery state
	float SimTime = 0.f;
	float MatchTimerLeftS = 300.f;
	float ArtyCooldownLeftS = 0.f;
	bool bHasLastAim = false;
	FVector2D LastAimXY = FVector2D::ZeroVector;
	float LastMissionTime = -1000.f;
	int32 LastStage = 0;
	float BiasAlongM = 0.f;
	float BiasCrossM = 0.f;
	int32 MissionSeq = 0;
	int32 TotalArtyImpacts = 0;
	int32 TotalKillsRecorded = 0;
	float LastWhistleSfxT = -10.f;
	float LastFlightSfxT = -10.f;
	float LastRubbleSfxT = -10.f;
	bool bAutoBarrage = false;
	float NextAutoBarrageT = 4.0f;

	// Kill feed & banners
	TArray<FP6KillFeedItem> KillFeed;
	TArray<FP6SalvoCard> SalvoCards;
	int32 KillFeedSeq = 0;
	float RecentKillChainTime = -10.f;
	int32 RecentKillChainCount = 0;
	FString StatusBannerRu;
	float StatusBannerTimeLeft = 0.f;
	FString StreakBannerRu;
	float StreakBannerTimeLeft = 0.f;

	// Performance telemetry
	float LiveFPS = 60.f;
	float LiveFrameMs = 16.6f;
	float LiveGameMs = 2.0f;
	float AvgFPS = 60.f;
	double FpsAccTime = 0.0;
	int32 FpsAccFrames = 0;
	float ReportWriteAcc = 0.f;
	struct FPerSecSample
	{
		int32 Sec = 0;
		float FPS = 60.f;
		float FrameMs = 16.6f;
		float GameMs = 2.f;
		float Crimson = 0.f;
		float Fog = 0.f;
		int32 Alive = 0;
	};
	TArray<FPerSecSample> PerfHistory;
	float PerfSampleAcc = 0.f;
	int32 NextPerfSec = 1;

	// Auto-verification driver (-P6AutoVerify & -P6FullAutoVerify & -P6CaptureMothershipPlayerView & -P6TestPlayerHuntAndSightings)
	bool bAutoVerifyMode = false;
	bool bFullAutoVerifyMode = false;
	bool bCaptureMothershipPlayerMode = false;
	bool bTestPlayerHuntMode = false;
	bool bTestHunterPpo80Mode = false;
	int32 AutoVerifyStep = 0;
	float AutoVerifyTimer = 0.f;
	FString PendingShotPath;
	FDelegateHandle ShotDelegateHandle;
	bool bVerifyFlirOk = false;
	bool bVerifyF6AcroOk = false;
	bool bVerifyGogglesOk = false;
	bool bVerifyMatchReportOk = false;
	bool bVerifyGcPassed = false;
	int32 VerifyVisibleFallingShells = 0;
	int32 VerifyReconAiBoxes = 0;
	int32 VerifyMaxMovingAgents = 0;
	float VerifyCrimsonPeak = 0.f;
	float VerifyFogPeak = 0.f;
	int32 VerifyPeakFpvAudioVoices = 0;
	bool bVerifyMothershipAudioOk = false;
	int32 PlayerMothershipKills = 0;
	bool bCapturedFiveMinResult = false;
	int32 FiveMinSoldiersAlive = 72;
	int32 FiveMinAAAlive = 38;
	float FiveMinDestroyedPct = 0.f;
	TArray<FP6KillFeedItem> FullMatchKillFeedLog;

	FP6MothershipSystem MothershipSys;
	FP6FpvSwarmSystem FpvSys;
	FP6InfantryALifeSystem InfantrySys;
	FP6AirDefenseSystem AirDefenseSys;

	void TickFullAutoVerify(float DeltaTime);
	void TickCaptureMothershipPlayerView(float DeltaTime);
	void TickTestPlayerHuntAndSightings(float DeltaTime);
	void TickTestHunterPPO80(float DeltaTime);
	int32 VerifySalvo1Shells = 0;
	int32 VerifySalvo2Shells = 0;
	int32 VerifySalvo3Shells = 0;
	float VerifyTest1Crimson = 0.f;
	float VerifyTest1Fog = 0.f;

	// Building/Floor Dataset Capture state
	bool bDatasetCaptureMode = false;
	bool bDatasetCaptureSelfTest = false;
	bool bCaptureCombatPaused = false;
	bool bDatasetDirInitialized = false;
	void EnsureDatasetDirReady();
	int32 DatasetCaptureHideFrames = 0;
	int32 DatasetSavedCount = 0;
	int32 DatasetNextIndex = 1;
	int32 DatasetTourCursor = -1;
	FString DatasetOutDir = TEXT("D:/drone_ai_demos/pripyat_p6_indoor_nav_batch1");
	FString PendingDatasetShotPath;
	FString PendingDatasetMetaJson;
	float NearBuildingUncullAcc = 0.f;
	TSet<FString> FullyUnculledBuildings;
	void TickDatasetCaptureSelfTest(float DeltaTime);
	float VerifyTest2Crimson = 0.f;
	float VerifyTest2Fog = 0.f;
	float VerifyTest3PeakCrimson = 0.f;
	float VerifyTest3PeakFog = 0.f;
	float VerifyTest3DissCrimson = 0.f;
	float VerifyTest3DissFog = 0.f;
	bool bVerifyConfigReloadOk = false;
	bool bVerifyPanoramaToggledOk = false;
	float VerifyRooftop6DistrictsFPS = 0.f;
	TArray<float> VerifyBarrageFpsSamples;
	TArray<TWeakObjectPtr<AActor>> FarCityPanoramaActors;
	TArray<TWeakObjectPtr<class UHierarchicalInstancedStaticMeshComponent>> OvergrowthHISMs;
	bool bWholeCityPanoramaActive = false;

	struct FP6FoliageCanopyNode
	{
		FVector RootLoc = FVector::ZeroVector;
		FVector CanopyCenter = FVector::ZeroVector;
		float RadiusCm = 180.f;
		bool bHasLeaves = true;
	};

	struct FFallingLeafCluster
	{
		FVector Pos = FVector::ZeroVector;
		FVector Vel = FVector::ZeroVector;
		FRotator Rot = FRotator::ZeroRotator;
		FVector SpinVel = FVector::ZeroVector;
		float Scale = 1.f;
		float GroundZ = -45.f;
		float Phase = 0.f;
		float Age = 0.f;
	};

	TArray<TWeakObjectPtr<AActor>> P6TreeActors;
	TArray<FP6FoliageCanopyNode> CanopyNodes;
	TArray<FFallingLeafCluster> ActiveFallingLeaves;
	FVector4 BlastSlots[4] = {
		FVector4(0.f, 0.f, 0.f, -100.f),
		FVector4(0.f, 0.f, 0.f, -100.f),
		FVector4(0.f, 0.f, 0.f, -100.f),
		FVector4(0.f, 0.f, 0.f, -100.f),
	};
	FVector4 BlastPowerVec = FVector4(0.f, 0.f, 0.f, 0.f);
	int32 BlastSlotCursor = 0;
	float LastBlastWaveT = -100.f;
	int32 GroundLeafCursor = 0;
	int32 TreeShakeEventsCount = 0;
	int32 FallenLeavesOnGroundCount = 0;

	void IndexP6FoliageCanopies();
	void TriggerFoliageBlastWave(const FVector& ImpLoc, float FloorZ, int32 SalvoShells);
	void TickFallingLeaves(float DeltaTime);

	void UpdateVisualPanoramaMode(bool bForceApply = false);
	void ClearOvergrowthInBox(const FVector& BoxCenter, const FVector& BoxHalfExt, float YawRad);

	void BakeGroundGrid();
	void DiscoverSceneActors();
	void LoadAssetsAndAudio();
	void SpawnPools();
	void SpawnGarrisonAndCrates();
	void ApplyRenderCVars();

	void TickIncomingShells(float DeltaTime);
	void TickFlipbooks(float DeltaTime);
	void TickSmokesAndShards(float DeltaTime);
	void TickAtmosphere(float DeltaTime);
	void TickAudioQueue(float DeltaTime);
	void TickSectionCollapses(float DeltaTime);
	void TickSuppressionRecovery();
	void TickAutoVerify(float DeltaTime);

	void DetonateShell(FIncomingShell& Sh);
	void ApplyBarrageAtmosphere(bool bForceReset);
	void RegisterAtmosphereImpact(int32 SalvoShells);
	void SpawnArtilleryHEExplosion(const FVector& ImpLoc, const FVector& ImpNorm, float FloorZ, bool bBldgHit, int32 SalvoShells);
	void SpawnGroundCrater(const FVector& Loc, const FVector& Norm, float DiamCm);
	void SpawnScorchDecal(const FVector& Loc, const FVector& Norm, float RadiusCm);
	void SpawnSmokePuff(const FVector& Loc, const FVector& Vel, float Sc0, float Sc1, float Dur, bool bIsDust);
	void SpawnShardBurst(const FVector& Loc, const FVector& Norm, float FloorZ, int32 Count);

	FP6CompBreachState* EnsureCompBreachState(UStaticMeshComponent* Comp);
	bool ApplyAptBoxToComp(UStaticMeshComponent* Comp, const FVector& Center, float YawRad, const FVector& HalfExt);
	bool ApplyDirectAptSlotToComp(UStaticMeshComponent* Comp, int32 FixedSlot, const FVector& Center, float YawRad, const FVector& HalfExt);
	bool ApplyHoleToComp(UStaticMeshComponent* Comp, const FVector4& HoleVec);
	void UncullWingInteriors(const FString& BKey, int32 Wing, float ZLo, float ZHi);
	bool MakeSixApartmentBreach(const FVector& ImpLoc, const FVector& ImpNorm, const FString& HitBKeyHint, FP6KillOBB& OutKillOBB);
	bool MakeBuildingCrater(const FVector& ImpLoc, const FVector& ImpNorm, float DiamCm);
	void BuildWideBuildingSections();
	void GetWideSectionBoundsLocal(const FP6WideBldgGeom& G, int32 SecIdx, float& OutLx0, float& OutLx1) const;
	bool ClassifyWideBuildingSection(const FVector& WorldPt, float PadCm, FString& OutBKey, int32& OutSecIdx, const FString* HintBKey = nullptr) const;
	static FString GetSectionNameRu(int32 SecIdx);
	void TriggerWideSectionCollapse(const FString& BKey, int32 SecIdx, int32 MissionId);
	FString FindBuildingKeyForHit(AActor* HitAct, const FVector& HitLoc) const;
	static bool PointInOBB(const FP6KillOBB& OBB, const FVector& Pt);

	void NeutralizeUnit(FP6GarrisonUnit& Unit, const FString& AttackerRu, const FString& WeaponTag, const FString& BadgeRu, bool bTriggerChain);
	void PushKillFeedEvent(const FString& AttackerRu, const FString& WeaponTag, const FString& BadgeRu, const FString& VictimRu, bool bFriendly, bool bIsHVT, bool bTriggerChain);
};

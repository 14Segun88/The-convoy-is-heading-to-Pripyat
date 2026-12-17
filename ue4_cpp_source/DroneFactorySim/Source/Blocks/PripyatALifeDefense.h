#pragma once

#include "CoreMinimal.h"
#include "PripyatP6Types.h"

class APripyatP6CombatManager;
class ASkeletalMeshActor;
class AStaticMeshActor;
class APointLight;
class USkeletalMesh;
class UAnimSequence;
class UPripyatSoldierAnimInstance;

enum class ESoldierState : uint8
{
	Idle = 0,
	Move = 1,
	Relocate = 2,
	ClimbStairs = 3,
	DescendStairs = 4,
	EvadeRoll = 5,
	OnPost = 6,
	Reloading = 7,
	DeadLinger = 8
};

enum class ETacticalStance : uint8
{
	Standing = 0,
	CrouchedCover = 1,
	PeekingAim = 2,
	HipFireMove = 3
};

struct FSoldierAgent
{
	int32 UnitIdx = -1;
	ESoldierState State = ESoldierState::Idle;
	TWeakObjectPtr<ASkeletalMeshActor> Actor;
	bool bUsingGunnerMesh = false;
	bool bAAOperating = false;
	bool bAAReloadingPose = false;
	bool bDispersalStarted = false;
	bool bPausedInTest = false;

	FString CurClip;
	float YawDeg = 0.f;
	float TargetYawDeg = 0.f;
	float MoveDelay = 0.f;
	float SpeedCmS = 380.f;
	float CurrentSpeedCmS = 0.f;
	FString MoveClip = TEXT("Jog");
	bool bRelocateMode = false;

	ETacticalStance Stance = ETacticalStance::Standing;
	float AimPitchDeg = 0.f;
	float TargetAimPitchDeg = 0.f;
	float LookYawDeg = 0.f;
	float TargetLookYawDeg = 0.f;
	float NextIdleLookTime = 2.5f;
	float CoverDuckTimer = 0.f;
	float AimPrepTimer = 0.f;
	float StanceHoldTimer = 0.f;
	bool bFullDetailLod = true;

	TArray<FVector> Path;
	int32 PathIdx = 0;

	// Target slot after path/climb
	bool bHasPendingSlot = false;
	int32 PendingSlotIdx = -1;
	FVector PostTargetLoc = FVector::ZeroVector;
	float PostTargetYaw = 0.f;
	FString PostSurface = TEXT("ground");
	FString PostBKey;
	FVector2D PostWinNorm = FVector2D(1.f, 0.f);
	bool bPostToMount = false;

	// Stair climb interpolation (interior stairwell shaft)
	FVector ClimbFrom = FVector::ZeroVector;
	FVector ClimbTo = FVector::ZeroVector;
	FVector StairDoorExterior = FVector::ZeroVector;
	FVector StairShaftInsideXY = FVector::ZeroVector;
	bool bHiddenInStairwell = false;
	float ClimbElapsed = 0.f;
	float ClimbDur = 1.f;
	bool bPostDescendHasSlot = false;

	// Evade anim timer
	float EvadeTimer = 0.f;

	// AK-47 anti-drone combat
	int32 MagAmmo = 30;
	int32 SpareMags = 3;
	float ReloadTimer = 0.f;
	float BurstCooldown = 0.f;
	float ShotCooldown = 0.f;
	float NextSfxTime = 0.f;
	int32 BurstLeft = 0;

	// A-Life timers
	float NextPatrolTime = 18.f;
	float DeathLingerLeft = 0.f;
};

struct FExplosionHotZone
{
	FVector Loc = FVector::ZeroVector;
	float RadiusCm = 3200.f;
	float ExpiresAt = 0.f;
};

class BLOCKS_API FP6InfantryALifeSystem
{
public:
	void Init(APripyatP6CombatManager* InMgr);
	void Reset();
	void Tick(float Dt, float SimTime);

	void NotifyExplosionHotZone(const FVector& Loc, float RadiusCm, float DurationS);
	void NotifyUnitKilled(int32 UnitIdx);
	void NotifyUnitDamaged(int32 UnitIdx, bool bHeadArea = false);
	void SetGunnerMode(int32 SoldierUnitIdx, bool bGunner, bool bReloadingAA);
	void SyncGunnerPoseToMount(int32 SoldierUnitIdx, const FVector& StandLoc, float AimYawDeg, bool bReloadingAA, bool bFiringAA);
	void SetSkeletalWarmHighlight(bool bEnableWarm);
	bool IsMountManned(int32 MountUnitIdx, float SimTime) const;
	void SetHalfPersonnelPaused(bool bEnable);
	bool IsUnitPausedInTest(int32 UnitIdx) const;
	int32 GetPausedPersonnelCount() const;

	int32 GetAKShotsFired() const { return AKShotsFired; }
	int32 GetALifeRelocations() const { return ALifeRelocations; }
	int32 GetALifePatrolMoves() const { return ALifePatrolMoves; }
	int32 GetMovingAgentCount() const;
	const TArray<FExplosionHotZone>& GetHotZones() const { return HotZones; }
	const TArray<FSoldierAgent>& GetAgents() const { return Agents; }

private:
	APripyatP6CombatManager* Mgr = nullptr;
	USkeletalMesh* MeshSamurai = nullptr;
	USkeletalMesh* MeshGunner = nullptr;
	UMaterialInterface* CachedWarmMat = nullptr;
	TMap<FString, UAnimSequence*> Clips;
	TMap<FString, bool> ClipLooping;
	TMap<FString, float> ClipRefSpeed;

	TArray<FSoldierAgent> Agents;
	TArray<FExplosionHotZone> HotZones;
	int32 PathBudgetThisFrame = 0;
	int32 FireCursor = 0;
	int32 PatrolCursor = 0;
	float NextPatrolCheckT = 6.0f;
	float LastAKSfxT = -10.f;

	int32 AKShotsFired = 0;
	int32 ALifeRelocations = 0;
	int32 ALifePatrolMoves = 0;

	UPripyatSoldierAnimInstance* GetOrInitAnimInst(FSoldierAgent& Ag);
	void PlayClip(FSoldierAgent& Ag, const FString& ClipKey, float PlayRate = 1.f);
	void PlayBaseClip(FSoldierAgent& Ag, const FString& ClipKey, float PlayRate = 1.f, float BlendDur = 0.18f);
	void PlayUpperClip(FSoldierAgent& Ag, const FString& ClipKey, bool bLoop = false, float PlayRate = 1.f, float Weight = 0.92f, float BlendInS = 0.08f, float BlendOutS = 0.18f);
	void ClearUpperClip(FSoldierAgent& Ag, float BlendOutS = 0.18f);
	FVector GetMuzzleWorldLoc(const FSoldierAgent& Ag, const FVector& FallbackEye, const FVector& AimDir) const;
	FVector ComputeBuildingInteriorShaftXY(const FString& BKey, const FVector& DoorLoc, const FVector& ElevatedLoc) const;
	void SyncTransform(const FSoldierAgent& Ag, const FVector& Loc);
	bool FindNavOrStreetPath(const FVector& Start, const FVector& Goal, TArray<FVector>& OutPath);
	bool DispatchAgentToPos(FSoldierAgent& Ag, const FVector& GoalLoc, float GoalYaw, const FString& GoalSurface, const FString& GoalBKey, const FVector& GoalEntry, float SpeedCmS, float DelayS, const FString& MoveClip, bool bRelocate);
	bool PickSafeTacticalSlot(const FSoldierAgent& Ag, bool bRequireAirCover, int32& OutSlotIdx) const;
	bool IsInHotZone(const FVector& Pt) const;
	void TickAgentMovement(FSoldierAgent& Ag, float Dt);
	void TickAgentAKCombat(FSoldierAgent& Ag, float Dt, float SimTime, bool bAllowTraceThisFrame);
};

struct FAAMountState
{
	int32 UnitIdx = -1;
	FString CalTag = TEXT("AA_23MM");
	int32 ClipSize = 40;
	int32 Ammo = 40;
	int32 ClipsLeft = 3;
	bool bOutOfAmmo = false;
	bool bReloading = false;
	float ReloadTimer = 0.f;
	int32 BurstLeft = 0;
	float ShotCooldown = 0.f;
	float BurstCooldown = 0.8f;
	float AimYaw = 0.f;
	float AimPitch = 22.f;
	float RecoilT = 0.f;
	float NextSfxTime = 0.f;
	bool bHasFlareConeLOS = false;

	// Toyota Pickup A-Life road relocation
	bool bRelocating = false;
	FVector RelocGoal = FVector::ZeroVector;
	float RelocGoalYaw = 0.f;
};

struct FBallisticTracer
{
	TWeakObjectPtr<AStaticMeshActor> Actor;
	FVector OriginPos = FVector::ZeroVector;
	FVector Pos = FVector::ZeroVector;
	FVector Vel = FVector::ZeroVector;
	float TraveledCm = 0.f;
	float MaxRangeCm = 350000.f;
	float LengthCm = 340.f;
	float ThickScale = 0.40f;
	bool bTargetsAir = true;
	int32 ShooterUnitIdx = -1;
	bool bIsAK762 = false;
	bool bShooterCrippled = false;
	bool bHitChecked = false;
	bool bWhizPlayed = false;
};

class BLOCKS_API FP6AirDefenseSystem
{
public:
	void Init(APripyatP6CombatManager* InMgr);
	void Reset();
	void Tick(float Dt, float SimTime);

	void NotifyExplosionHotZone(const FVector& Loc, float RadiusCm);
	void FireSingleTracer(const FVector& Start, const FVector& Dir, float SpeedCmS, float MaxRangeCm, float ThickScale, bool bIsAK762, int32 ShooterUnitIdx, bool bShooterCrippled = false);
	bool LaunchPlayerSignalFlare(const FVector& Origin);

	bool HasActiveFlare() const { return bFlareActive; }
	bool HasActiveVisualLockOnMothership() const { return bActiveVisualLock; }
	FVector GetActiveFlareLoc() const { return FlareLoc; }
	float GetFlareTimeLeft() const { return bFlareActive ? FMath::Max(0.f, 22.f - FlareAge) : 0.f; }
	bool IsFlareConeVisibleFrom(const FVector& EyeLoc, const FVector& DroneLoc, float ConeCos = 0.58f) const;

	int32 GetFlaresLaunched() const { return FlaresLaunched; }
	int32 GetAAShotsFired() const { return AAShotsFired; }
	int32 GetAAReloadsCompleted() const { return AAReloadsCompleted; }
	int32 GetAAHitsOnMothership() const { return AAHitsOnMothership; }
	int32 GetAAHitsOnFpv() const { return AAHitsOnFpv; }
	int32 GetPickupRelocations() const { return PickupRelocations; }
	int32 GetActiveTracerCount() const { return ActiveTracers.Num(); }

private:
	APripyatP6CombatManager* Mgr = nullptr;

	TArray<FAAMountState> Mounts;
	TArray<TWeakObjectPtr<AStaticMeshActor>> PoolTracers;
	TArray<FBallisticTracer> ActiveTracers;
	int32 TracerCursor = 0;
	UMaterialInterface* CachedTracerAkMat = nullptr;
	UMaterialInterface* CachedTracerAaMat = nullptr;

	TWeakObjectPtr<AStaticMeshActor> FlareActor;
	TWeakObjectPtr<AStaticMeshActor> FlareParachuteActor;
	TWeakObjectPtr<UStaticMeshComponent> FlareExhaustComp;
	TWeakObjectPtr<UStaticMeshComponent> FlareBurnCoreComp;
	TWeakObjectPtr<APointLight> FlareLight;
	bool bFlareActive = false;
	bool bFlareRising = false;
	FVector FlareStart = FVector::ZeroVector;
	FVector FlareApex = FVector::ZeroVector;
	FVector FlareLoc = FVector::ZeroVector;
	FVector FlarePrevLoc = FVector::ZeroVector;
	float FlareAge = 0.f;
	float FlareSmokeAcc = 0.f;
	float LastFlareLaunchT = -30.f;

	bool bActiveVisualLock = false;
	int32 SpotCursor = 0;
	int32 InfantrySpotCursor = 0;
	int32 FlareLosCursor = 0;
	int32 FireLosCursor = 0;
	float LastTickSimTime = 0.f;
	float LastAASfxT = -10.f;
	float LastWhizSfxT = -10.f;

	int32 FlaresLaunched = 0;
	int32 AAShotsFired = 0;
	int32 AAReloadsCompleted = 0;
	int32 AAHitsOnMothership = 0;
	int32 AAHitsOnFpv = 0;
	int32 PickupRelocations = 0;

	void UpdateSignalFlare(float Dt, float SimTime);
	void LaunchSignalFlare(const FVector& Origin, const FVector& TowardLoc, float SimTime, const FString& ReasonRu = TEXT("БПЛА"));
	void SyncMountVisuals(FAAMountState& M, float ExtraPitch, bool bFiringNow);
	void TickTracers(float Dt, float SimTime);
};

#pragma once

#include "CoreMinimal.h"
#include "GameFramework/Pawn.h"
#include "PripyatP6Types.h"
#include "PripyatSoldierPawn.generated.h"

class UCameraComponent;
class USkeletalMeshComponent;
class UStaticMeshComponent;
class UPointLightComponent;
class UPostProcessComponent;
class UAnimSequence;
class AStaticMeshActor;
class APripyatP6CombatManager;

UCLASS()
class BLOCKS_API APripyatSoldierPawn : public APawn
{
	GENERATED_BODY()

public:
	APripyatSoldierPawn();

	virtual void BeginPlay() override;
	virtual void Tick(float DeltaTime) override;

	void SetCombatManager(APripyatP6CombatManager* InMgr);
	void ApplySpawnSpot(int32 Index);
	void ForcePoseAndTarget(const FVector& NewLoc, const FRotator& NewEyeRot);

	void TriggerArtilleryBlastShake(const FVector& ImpactLoc, int32 SalvoShells, bool bBuildingHit);
	void ResetBlastShakePeak() { BlastShakePeakDeg = 0.f; }
	float GetBlastShakePeakDeg() const { return BlastShakePeakDeg; }
	EP6CameraMode GetCameraMode() const { return CameraMode; }
	void SetCameraMode(EP6CameraMode NewMode);
	void SetThirdPersonWarmHighlight(bool bEnableWarm);
	void ApplyIncomingDamage(float RawDmg, const FVector& SourceLoc, const FString& WeaponRu);
	void IncrementPlayerKill() { ++PlayerKills; }

	// HUD state accessors
	float GetHP() const { return HP; }
	float GetMaxHP() const { return MaxHP; }
	float GetArmor() const { return Armor; }
	int32 GetMedkits() const { return Medkits; }
	int32 GetMagAmmo() const { return MagAmmo; }
	int32 GetMagSize() const { return MagSize; }
	int32 GetReserveAmmo() const { return ReserveAmmo; }
	int32 GetGrenades() const { return Grenades; }
	bool IsFullAuto() const { return bFullAuto; }
	bool IsADS() const { return bADS; }
	float GetADSAlpha() const { return ADSAlpha; }
	bool IsReloading() const { return ReloadTimeLeft > 0.f; }
	float GetReloadProgress() const { return (ReloadTimeLeft > 0.f && ReloadDur > 0.01f) ? (1.f - ReloadTimeLeft / ReloadDur) : 0.f; }
	float GetSpreadDeg() const { return SpreadDeg; }
	bool HasHitMarker() const { return HitMarkerTimeLeft > 0.f; }
	bool HasKillMarker() const { return bKillMarker; }
	bool HasDamageFlash() const { return DamageFlashLeft > 0.f; }
	bool IsNearCrate() const { return bNearCrate; }
	const FString& GetRoofClimbPromptRu() const { return RoofClimbPromptRu; }
	bool IsMouseLocked() const { return bMouseLocked; }
	int32 GetPlayerKills() const { return PlayerKills; }
	bool IsCrouched() const { return bCrouched; }
	bool IsDowned() const { return DownedRespawnLeft > 0.f; }
	float GetDownedLeft() const { return DownedRespawnLeft; }
	FVector GetActiveCameraLocation() const;
	void SetSuppressWeaponView(bool bSuppress);
	void GetCurrentCameraViewForCapture(FVector& OutLoc, FRotator& OutRot, float& OutFovDeg) const;
	bool IsDatasetFreeFly() const { return bDatasetFreeFly; }

private:
	struct FBrassShell
	{
		TWeakObjectPtr<AStaticMeshActor> Actor;
		FVector Loc = FVector::ZeroVector;
		FVector Vel = FVector::ZeroVector;
		FRotator Rot = FRotator::ZeroRotator;
		float SpinRate = 750.f;
		float Elapsed = 0.f;
		float Dur = 0.85f;
	};

	struct FFpsTracer
	{
		TWeakObjectPtr<AStaticMeshActor> Actor;
		FVector Start = FVector::ZeroVector;
		FVector Dir = FVector::ForwardVector;
		FRotator Rot = FRotator::ZeroRotator;
		float Head = 60.f;
		float MaxDist = 1000.f;
		float Len = 300.f;
		float Speed = 26000.f;
	};

	struct FGP25Round
	{
		TWeakObjectPtr<AStaticMeshActor> Actor;
		FVector Loc = FVector::ZeroVector;
		FVector Vel = FVector::ZeroVector;
		float Elapsed = 0.f;
	};

	struct FQueuedShake
	{
		float DelayLeft = 0.f;
		float Amp = 0.f;
		float Dur = 0.5f;
	};

	UPROPERTY() USceneComponent* RootScene = nullptr;
	UPROPERTY() UCameraComponent* CamComp = nullptr;
	UPROPERTY() USkeletalMeshComponent* ArmsComp = nullptr;
	UPROPERTY() UStaticMeshComponent* AkBodyComp = nullptr;
	UPROPERTY() UStaticMeshComponent* AkMagAComp = nullptr;
	UPROPERTY() UStaticMeshComponent* AkMagBComp = nullptr;
	UPROPERTY() UStaticMeshComponent* AkBoltComp = nullptr;
	UPROPERTY() UPointLightComponent* MuzzleLightComp = nullptr;
	UPROPERTY() UPostProcessComponent* ReconThermalPP = nullptr;
	UPROPERTY() UAnimSequence* ReloadAnim = nullptr;
	UPROPERTY() USkeletalMeshComponent* ThirdPersonBodyComp = nullptr;
	UPROPERTY() USkeletalMesh* TpMeshSamurai = nullptr;
	UPROPERTY() UMaterialInterface* TpWarmMat = nullptr;
	UPROPERTY() UAnimSequence* TpClipGunIdle = nullptr;
	UPROPERTY() UAnimSequence* TpClipGunAim = nullptr;
	UPROPERTY() UAnimSequence* TpClipGunWalk = nullptr;
	UPROPERTY() UAnimSequence* TpClipTacJog = nullptr;
	UPROPERTY() UAnimSequence* TpClipCrouchIdle = nullptr;
	UPROPERTY() UAnimSequence* TpClipCrouchWalk = nullptr;
	FString CurrentTpClipKey;

	TWeakObjectPtr<APripyatP6CombatManager> CombatMgr;
	EP6CameraMode CameraMode = EP6CameraMode::SoldierAK47;
	float DownedRespawnLeft = 0.f;

	TArray<TWeakObjectPtr<AStaticMeshActor>> PoolBrass;
	TArray<TWeakObjectPtr<AStaticMeshActor>> PoolTracers;
	TArray<TWeakObjectPtr<AStaticMeshActor>> PoolGP25;
	int32 CursorBrass = 0;
	int32 CursorTracer = 0;
	int32 CursorGP25 = 0;

	TArray<FBrassShell> ActiveBrass;
	TArray<FFpsTracer> ActiveTracers;
	TArray<FGP25Round> ActiveGP25;
	TArray<FQueuedShake> QueuedShakes;

	// Soldier & Weapon state
	float ViewYaw = -152.f;
	float ViewPitch = 4.f;
	float EyeHeight = 168.f;
	float VerticalVel = 0.f;
	bool bGrounded = true;
	bool bCrouched = false;
	bool bSprinting = false;
	float Speed2D = 0.f;
	float BobPhase = 0.f;
	float NextStepPhase = PI;

	float HP = 100.f;
	float MaxHP = 100.f;
	float Armor = 50.f;
	float MaxArmor = 50.f;
	int32 Medkits = 2;
	int32 MagSize = 30;
	int32 MagAmmo = 30;
	int32 ReserveAmmo = 180;
	int32 MaxReserveAmmo = 300;
	int32 Grenades = 3;
	bool bFullAuto = true;
	bool bADS = false;
	float ADSAlpha = 0.f;

	float FireCd = 0.f;
	float ReloadTimeLeft = 0.f;
	float ReloadDur = 4.0f;
	int32 ReloadStage = 0;
	float BoltTimeLeft = 0.f;
	float FlashTimeLeft = 0.f;
	float HitMarkerTimeLeft = 0.f;
	bool bKillMarker = false;
	float DamageFlashLeft = 0.f;
	float SpreadDeg = 0.6f;
	bool bNearCrate = false;
	FString RoofClimbPromptRu;
	bool bMouseLocked = true;
	int32 PlayerKills = 0;
	int32 ShotSeq = 0;
	int32 BurstCount = 0;
	bool bWasFiring = false;

	// Spring-damper recoil + weapon kick
	float RecoilPitch = 0.f;
	float RecoilYaw = 0.f;
	float RecoilBack = 0.f;
	float RecoilBackVel = 0.f;
	float KickRoll = 0.f;
	float KickRollVel = 0.f;
	float KickZ = 0.f;
	float KickZVel = 0.f;

	// Proximity blast shake
	float ArtyShakeElapsed = 0.f;
	float ArtyShakeDur = 0.f;
	float ArtyShakeAmp = 0.f;
	float ArtyShakePhase = 0.f;
	float ArtyOffPitch = 0.f;
	float ArtyOffYaw = 0.f;
	float ArtyOffRoll = 0.f;
	float ArtyOffZ = 0.f;
	float BlastShakePeakDeg = 0.f;

	// Reload bone inverse reference transforms
	bool bRigInitialized = false;
	float LastAnimPos = -1.f;
	FTransform RelMagA = FTransform::Identity;
	FTransform RelMagB = FTransform::Identity;
	FTransform RelBolt = FTransform::Identity;
	FTransform RelBody = FTransform::Identity;
	const FName BoneMagA = FName(TEXT("bn_AK_magazin_055"));
	const FName BoneMagB = FName(TEXT("bn_AK_magazin1_056"));
	const FName BoneBolt = FName(TEXT("bn_AK_receiver_09"));
	const FName BoneBody = FName(TEXT("bn_AK_Grip_05"));

	// Viewmodel metrics
	const float SightYCm = 0.16f;
	const float SightZCm = 2.55f;
	const FVector MuzzleLocalCm = FVector(37.2f, 0.15f, -0.87f);
	const FVector HipLoc = FVector(26.0f, 11.0f, -7.5f);
	const FVector HipRotPYR = FVector(-5.0f, 12.0f, 1.5f);
	const FVector ReloadLoc = FVector(-2.0f, -4.0f, 3.5f);
	const FVector ReloadRotPYR = FVector(8.0f, 15.0f, 6.0f);
	float TracerBaseLenCm = 160.f;
	float TracerThickScale = 3.64f;

	void InitProjectilePools();
	void InitReloadRig();
	void GetEyeLocRot(FVector& OutLoc, FRotator& OutRot) const;
	void StepPhysics(float Dt, float Fwd, float Right, bool bSprint, bool bCrouch, bool bJump);
	void SyncCameraAndViewmodel(float Dt);
	void TickBlastShake(float Dt);
	void TickProjectiles(float Dt);
	void FireAKShot();
	void StartReload();
	void FireGP25();
	void CallArtilleryOnCrosshair();
	void UseMedkit();
	void SpawnTracer(const FVector& StartPt, const FVector& EndPt);
	void EjectBrassShell(const FVector& Loc, const FRotator& Rot);
	float GroundTraceZ(float Wx, float Wy, float RefZ) const;
	void StepFloorVertical(int32 FloorDelta);
	void StepDatasetFreeFly(float Dt, float Fwd, float Right, float UpIn, bool bBoost);
	void ToggleDatasetFreeFlyFromAnyCamera();
	bool bDatasetFreeFly = false;
	bool bSuppressWeaponView = false;
	float DatasetFlySpeed = 520.f;
};

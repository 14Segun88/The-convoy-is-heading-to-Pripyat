#include "PripyatSoldierPawn.h"
#include "PripyatP6CombatManager.h"
#include "PripyatMothershipPPO.h"
#include "PripyatFpvKamikaze.h"
#include "PripyatSoldierAnimInstance.h"

#include "Animation/AnimSequence.h"
#include "Camera/CameraComponent.h"
#include "Components/PointLightComponent.h"
#include "Components/PostProcessComponent.h"
#include "Components/SkeletalMeshComponent.h"
#include "Components/StaticMeshComponent.h"
#include "Engine/StaticMesh.h"
#include "Engine/StaticMeshActor.h"
#include "GameFramework/PlayerController.h"
#include "GenericPlatform/GenericPlatformMisc.h"
#include "InputCoreTypes.h"
#include "Kismet/GameplayStatics.h"
#include "Materials/MaterialInterface.h"

APripyatSoldierPawn::APripyatSoldierPawn()
{
	PrimaryActorTick.bCanEverTick = true;
	PrimaryActorTick.bStartWithTickEnabled = true;

	RootScene = CreateDefaultSubobject<USceneComponent>(TEXT("RootScene"));
	SetRootComponent(RootScene);

	CamComp = CreateDefaultSubobject<UCameraComponent>(TEXT("FirstPersonCam"));
	CamComp->SetupAttachment(RootScene);
	CamComp->SetFieldOfView(86.f);
	CamComp->bConstrainAspectRatio = false;

	ArmsComp = CreateDefaultSubobject<USkeletalMeshComponent>(TEXT("ArmsComp"));
	ArmsComp->SetupAttachment(RootScene);
	ArmsComp->SetCastShadow(false);
	ArmsComp->SetCollisionEnabled(ECollisionEnabled::NoCollision);
	ArmsComp->VisibilityBasedAnimTickOption = EVisibilityBasedAnimTickOption::AlwaysTickPoseAndRefreshBones;

	AkBodyComp = CreateDefaultSubobject<UStaticMeshComponent>(TEXT("AkBodyComp"));
	AkBodyComp->SetupAttachment(RootScene);
	AkBodyComp->SetCastShadow(false);
	AkBodyComp->SetCollisionEnabled(ECollisionEnabled::NoCollision);

	AkMagAComp = CreateDefaultSubobject<UStaticMeshComponent>(TEXT("AkMagAComp"));
	AkMagAComp->SetupAttachment(RootScene);
	AkMagAComp->SetCastShadow(false);
	AkMagAComp->SetCollisionEnabled(ECollisionEnabled::NoCollision);

	AkMagBComp = CreateDefaultSubobject<UStaticMeshComponent>(TEXT("AkMagBComp"));
	AkMagBComp->SetupAttachment(RootScene);
	AkMagBComp->SetCastShadow(false);
	AkMagBComp->SetCollisionEnabled(ECollisionEnabled::NoCollision);
	AkMagBComp->SetVisibility(false, true);

	AkBoltComp = CreateDefaultSubobject<UStaticMeshComponent>(TEXT("AkBoltComp"));
	AkBoltComp->SetupAttachment(RootScene);
	AkBoltComp->SetCastShadow(false);
	AkBoltComp->SetCollisionEnabled(ECollisionEnabled::NoCollision);

	MuzzleLightComp = CreateDefaultSubobject<UPointLightComponent>(TEXT("MuzzleLightComp"));
	MuzzleLightComp->SetupAttachment(RootScene);
	MuzzleLightComp->SetCastShadows(false);
	MuzzleLightComp->SetIntensity(0.f);
	MuzzleLightComp->SetAttenuationRadius(650.f);
	MuzzleLightComp->SetLightColor(FLinearColor(1.0f, 0.62f, 0.22f, 1.0f));

	ReconThermalPP = CreateDefaultSubobject<UPostProcessComponent>(TEXT("ReconThermalPP"));
	ReconThermalPP->SetupAttachment(RootScene);
	ReconThermalPP->bUnbound = true;
	ReconThermalPP->Priority = 5.0f;
	ReconThermalPP->bEnabled = false;
	ReconThermalPP->Settings.bOverride_ColorSaturation = true;
	ReconThermalPP->Settings.ColorSaturation = FVector4(0.05f, 0.05f, 0.05f, 1.f);
	ReconThermalPP->Settings.bOverride_ColorContrast = true;
	ReconThermalPP->Settings.ColorContrast = FVector4(1.38f, 1.38f, 1.38f, 1.f);
	ReconThermalPP->Settings.bOverride_ColorGain = true;
	ReconThermalPP->Settings.ColorGain = FVector4(1.12f, 1.15f, 1.18f, 1.f);

	ThirdPersonBodyComp = CreateDefaultSubobject<USkeletalMeshComponent>(TEXT("ThirdPersonBodyComp"));
	ThirdPersonBodyComp->SetupAttachment(RootScene);
	ThirdPersonBodyComp->SetMobility(EComponentMobility::Movable);
	ThirdPersonBodyComp->SetCastShadow(false);
	ThirdPersonBodyComp->SetCollisionEnabled(ECollisionEnabled::NoCollision);
	ThirdPersonBodyComp->SetCullDistance(95000.f);
	ThirdPersonBodyComp->VisibilityBasedAnimTickOption = EVisibilityBasedAnimTickOption::OnlyTickPoseWhenRendered;
	ThirdPersonBodyComp->SetVisibility(false, true);
}

void APripyatSoldierPawn::BeginPlay()
{
	Super::BeginPlay();

	if (USkeletalMesh* SkArms = LoadObject<USkeletalMesh>(nullptr, TEXT("/Game/Pripyat2009/AK47Kit/SK_FPS_Arms.SK_FPS_Arms")))
	{
		ArmsComp->SetSkeletalMesh(SkArms);
	}
	ReloadAnim = LoadObject<UAnimSequence>(nullptr, TEXT("/Game/Pripyat2009/AK47Kit/A_FPS_Reload_AK.A_FPS_Reload_AK"));
	if (ReloadAnim)
	{
		ReloadDur = FMath::Max(1.0f, ReloadAnim->GetPlayLength());
		ArmsComp->OverrideAnimationData(ReloadAnim, false, false, 0.f, 1.f);
	}
	if (UStaticMesh* SmBody = LoadObject<UStaticMesh>(nullptr, TEXT("/Game/Pripyat2009/AK47Kit/SM_FPS_AK47_Body.SM_FPS_AK47_Body")))
	{
		AkBodyComp->SetStaticMesh(SmBody);
	}
	if (UStaticMesh* SmMag = LoadObject<UStaticMesh>(nullptr, TEXT("/Game/Pripyat2009/AK47Kit/SM_FPS_AK47_Mag.SM_FPS_AK47_Mag")))
	{
		AkMagAComp->SetStaticMesh(SmMag);
		AkMagBComp->SetStaticMesh(SmMag);
	}
	if (UStaticMesh* SmBolt = LoadObject<UStaticMesh>(nullptr, TEXT("/Game/Pripyat2009/AK47Kit/SM_FPS_AK47_Bolt.SM_FPS_AK47_Bolt")))
	{
		AkBoltComp->SetStaticMesh(SmBolt);
	}

	TpMeshSamurai = LoadObject<USkeletalMesh>(nullptr, TEXT("/Game/Pripyat2009/P6Infantry/SK_P6_Soldier_Samurai.SK_P6_Soldier_Samurai"));
	TpWarmMat = LoadObject<UMaterialInterface>(nullptr, TEXT("/Game/Pripyat2009/DefenseKit/M_Def_Tracer_Warm.M_Def_Tracer_Warm"));
	TpClipGunIdle = LoadObject<UAnimSequence>(nullptr, TEXT("/Game/Pripyat2009/P6Infantry/Anims/A_P6_GunIdle.A_P6_GunIdle"));
	TpClipGunAim = LoadObject<UAnimSequence>(nullptr, TEXT("/Game/Pripyat2009/P6Infantry/Anims/A_P6_GunAim.A_P6_GunAim"));
	TpClipGunWalk = LoadObject<UAnimSequence>(nullptr, TEXT("/Game/Pripyat2009/P6Infantry/Anims/A_P6_GunWalk.A_P6_GunWalk"));
	TpClipTacJog = LoadObject<UAnimSequence>(nullptr, TEXT("/Game/Pripyat2009/P6Infantry/Anims/A_P6_TacJog.A_P6_TacJog"));
	TpClipCrouchIdle = LoadObject<UAnimSequence>(nullptr, TEXT("/Game/Pripyat2009/P6Infantry/Anims/A_P6_CrouchIdle.A_P6_CrouchIdle"));
	TpClipCrouchWalk = LoadObject<UAnimSequence>(nullptr, TEXT("/Game/Pripyat2009/P6Infantry/Anims/A_P6_CrouchWalk.A_P6_CrouchWalk"));
	if (ThirdPersonBodyComp && TpMeshSamurai)
	{
		ThirdPersonBodyComp->SetSkeletalMesh(TpMeshSamurai);
		ThirdPersonBodyComp->SetAnimationMode(EAnimationMode::AnimationBlueprint);
		ThirdPersonBodyComp->SetAnimInstanceClass(UPripyatSoldierAnimInstance::StaticClass());
		ThirdPersonBodyComp->InitAnim(true);
		if (UPripyatSoldierAnimInstance* AnimInst = Cast<UPripyatSoldierAnimInstance>(ThirdPersonBodyComp->GetAnimInstance()))
		{
			AnimInst->SetFallbackAndGripClips(TpClipGunIdle, TpClipGunIdle);
			if (UAnimSequence* InitClip = TpClipGunAim ? TpClipGunAim : TpClipGunIdle)
			{
				AnimInst->SetBaseClip(InitClip, true, 1.f, 0.05f, 0.f);
				CurrentTpClipKey = TpClipGunAim ? TEXT("GunAim") : TEXT("GunIdle");
			}
		}
		ThirdPersonBodyComp->SetVisibility(false, true);
	}

	InitProjectilePools();
	InitReloadRig();
}

void APripyatSoldierPawn::SetCombatManager(APripyatP6CombatManager* InMgr)
{
	CombatMgr = InMgr;
	if (!InMgr) return;
	InMgr->KeepAssetAlive(TpMeshSamurai);
	InMgr->KeepAssetAlive(TpWarmMat);
	InMgr->KeepAssetAlive(TpClipGunIdle);
	InMgr->KeepAssetAlive(TpClipGunAim);
	InMgr->KeepAssetAlive(TpClipGunWalk);
	InMgr->KeepAssetAlive(TpClipTacJog);
	InMgr->KeepAssetAlive(TpClipCrouchIdle);
	InMgr->KeepAssetAlive(TpClipCrouchWalk);
	const FP6NativeConfig& Cfg = InMgr->GetConfig();
	MaxHP = Cfg.MaxHP;
	HP = MaxHP;
	MaxArmor = Cfg.MaxArmor;
	Armor = MaxArmor;
	Medkits = Cfg.StartMedkits;
	MagSize = Cfg.MagSize;
	MagAmmo = MagSize;
	ReserveAmmo = Cfg.StartReserveAmmo;
	MaxReserveAmmo = Cfg.MaxReserveAmmo;
	Grenades = Cfg.StartGrenades;
	ApplySpawnSpot(0);
}

void APripyatSoldierPawn::ApplySpawnSpot(int32 Index)
{
	if (!CombatMgr.IsValid()) return;
	const TArray<FP6PlayerSpawnSpot>& Spawns = CombatMgr->GetPlayerSpawns();
	FVector Loc = CombatMgr->GetCityOffset() + FVector(-8900.f, 24500.f, 50.f);
	float YawD = -152.f;
	if (Spawns.IsValidIndex(Index))
	{
		Loc = Spawns[Index].Loc;
		YawD = Spawns[Index].YawDeg;
	}
	const float Gz = GroundTraceZ(Loc.X, Loc.Y, Loc.Z + 120.f);
	SetActorLocation(FVector(Loc.X, Loc.Y, FMath::Max(Gz, -400.f)));
	ViewYaw = YawD;
	ViewPitch = 4.f;
	VerticalVel = 0.f;
	bGrounded = true;
}

void APripyatSoldierPawn::ForcePoseAndTarget(const FVector& NewLoc, const FRotator& NewEyeRot)
{
	SetActorLocation(NewLoc);
	ViewPitch = FMath::Clamp(NewEyeRot.Pitch, -84.f, 84.f);
	ViewYaw = NewEyeRot.Yaw;
	SyncCameraAndViewmodel(0.016f);
}

void APripyatSoldierPawn::InitProjectilePools()
{
	UWorld* W = GetWorld();
	if (!W) return;
	const FVector Park(0.f, 0.f, -16300.f);
	FActorSpawnParameters Sp;
	Sp.SpawnCollisionHandlingOverride = ESpawnActorCollisionHandlingMethod::AlwaysSpawn;

	UStaticMesh* ShellSM = LoadObject<UStaticMesh>(nullptr, TEXT("/Game/Pripyat2009/AK47Kit/SM_FPS_Shell_762.SM_FPS_Shell_762"));
	UStaticMesh* TracerSM = LoadObject<UStaticMesh>(nullptr, TEXT("/Game/Pripyat2009/DefenseKit/SM_Def_Tracer.SM_Def_Tracer"));
	UMaterialInterface* AkTracerMat = LoadObject<UMaterialInterface>(nullptr, TEXT("/Game/Pripyat2009/Materials/M_VFX_Tracer_AK_HDR.M_VFX_Tracer_AK_HDR"));
	UMaterialInterface* TracerMat = AkTracerMat ? AkTracerMat : LoadObject<UMaterialInterface>(nullptr, TEXT("/Game/Pripyat2009/DefenseKit/M_Def_Tracer_Warm.M_Def_Tracer_Warm"));
	if (TracerSM)
	{
		const FBoxSphereBounds Bnd = TracerSM->GetBounds();
		if (Bnd.BoxExtent.X > 1.f) TracerBaseLenCm = 2.f * Bnd.BoxExtent.X;
		if (Bnd.BoxExtent.Y > 0.05f) TracerThickScale = 10.5f / (2.f * Bnd.BoxExtent.Y);
	}

	auto SpawnSimple = [&](UStaticMesh* M, UMaterialInterface* Mat, const FVector& Sc) -> AStaticMeshActor*
	{
		if (!M) return nullptr;
		AStaticMeshActor* A = W->SpawnActor<AStaticMeshActor>(Park, FRotator::ZeroRotator, Sp);
		if (!A) return nullptr;
		A->SetMobility(EComponentMobility::Movable);
		A->SetActorHiddenInGame(true);
		if (UStaticMeshComponent* SMC = A->GetStaticMeshComponent())
		{
			SMC->SetMobility(EComponentMobility::Movable);
			SMC->SetStaticMesh(M);
			if (Mat) SMC->SetMaterial(0, Mat);
			SMC->SetWorldScale3D(Sc);
			SMC->SetCastShadow(false);
			SMC->SetCollisionEnabled(ECollisionEnabled::NoCollision);
			SMC->SetVisibility(false, true);
		}
		return A;
	};

	for (int32 i = 0; i < 16; ++i)
	{
		if (AStaticMeshActor* Sh = SpawnSimple(ShellSM, nullptr, FVector(0.65f, 0.65f, 0.65f))) PoolBrass.Add(Sh);
		if (AStaticMeshActor* Tr = SpawnSimple(TracerSM, TracerMat, FVector(1.f, TracerThickScale, TracerThickScale))) PoolTracers.Add(Tr);
	}
	for (int32 i = 0; i < 3; ++i)
	{
		if (AStaticMeshActor* Gp = SpawnSimple(TracerSM, TracerMat, FVector(0.32f, 1.8f, 1.8f))) PoolGP25.Add(Gp);
	}
}

void APripyatSoldierPawn::InitReloadRig()
{
	if (!ArmsComp || !ReloadAnim || bRigInitialized) return;
	if (ArmsComp->GetBoneIndex(BoneMagA) == INDEX_NONE ||
		ArmsComp->GetBoneIndex(BoneMagB) == INDEX_NONE ||
		ArmsComp->GetBoneIndex(BoneBolt) == INDEX_NONE)
	{
		return;
	}
	ArmsComp->SetPosition(0.f, false);
	ArmsComp->RefreshBoneTransforms();
	RelMagA = ArmsComp->GetSocketTransform(BoneMagA, RTS_Component).Inverse();
	RelBolt = ArmsComp->GetSocketTransform(BoneBolt, RTS_Component).Inverse();
	if (ArmsComp->GetBoneIndex(BoneBody) != INDEX_NONE)
	{
		RelBody = ArmsComp->GetSocketTransform(BoneBody, RTS_Component).Inverse();
	}
	ArmsComp->SetPosition(ReloadDur, false);
	ArmsComp->RefreshBoneTransforms();
	RelMagB = ArmsComp->GetSocketTransform(BoneMagB, RTS_Component).Inverse();

	ArmsComp->SetPosition(0.f, false);
	ArmsComp->RefreshBoneTransforms();
	LastAnimPos = 0.f;
	bRigInitialized = true;
}

float APripyatSoldierPawn::GroundTraceZ(float Wx, float Wy, float RefZ) const
{
	UWorld* W = GetWorld();
	if (!W) return CombatMgr.IsValid() ? CombatMgr->FastGroundZ(Wx, Wy) : 0.f;
	FCollisionQueryParams QP(SCENE_QUERY_STAT(P6PlayerGround), false);
	QP.AddIgnoredActor(this);
	if (CombatMgr.IsValid()) QP.AddIgnoredActors(CombatMgr->GetAllIgnoreActorsForPlayer());
	FHitResult Hit;
	if (W->SweepSingleByChannel(Hit, FVector(Wx, Wy, RefZ + 55.f), FVector(Wx, Wy, RefZ - 2200.f), FQuat::Identity, ECC_Visibility, FCollisionShape::MakeSphere(26.f), QP))
	{
		return Hit.ImpactPoint.Z;
	}
	return CombatMgr.IsValid() ? CombatMgr->FastGroundZ(Wx, Wy) : 0.f;
}

void APripyatSoldierPawn::TriggerArtilleryBlastShake(const FVector& ImpactLoc, int32 SalvoShells, bool bBuildingHit)
{
	const float MaxR = CombatMgr.IsValid() ? CombatMgr->GetConfig().ShakeMaxRadiusM : 165.f;
	const float DistM = FVector::Dist(ImpactLoc, GetActorLocation() + FVector(0.f, 0.f, 100.f)) * 0.01f;
	if (DistM > MaxR) return;

	float TierMul = (SalvoShells <= 4) ? 0.85f : ((SalvoShells <= 9) ? 1.15f : 1.42f);
	if (bBuildingHit) TierMul *= 1.15f;
	const float DelayS = FMath::Clamp(DistM / 343.f, 0.f, 0.55f);
	const float Atten = FMath::Pow(1.f - DistM / MaxR, 1.40f);
	const float Amp = FMath::Min(2.6f, 1.85f * TierMul * Atten);
	const float DurS = FMath::Min(1.15f, 0.48f + 0.36f * TierMul * Atten);

	if (QueuedShakes.Num() >= 16) QueuedShakes.RemoveAt(0);
	QueuedShakes.Add({DelayS, Amp, DurS});
}

void APripyatSoldierPawn::TickBlastShake(float Dt)
{
	for (int32 i = QueuedShakes.Num() - 1; i >= 0; --i)
	{
		QueuedShakes[i].DelayLeft -= Dt;
		if (QueuedShakes[i].DelayLeft <= 0.f)
		{
			const float Amp = QueuedShakes[i].Amp;
			const float Dur = QueuedShakes[i].Dur;
			ArtyShakeAmp = FMath::Min(2.8f, FMath::Sqrt(ArtyShakeAmp * ArtyShakeAmp + Amp * Amp));
			ArtyShakeDur = FMath::Max(ArtyShakeDur - ArtyShakeElapsed, Dur);
			ArtyShakeElapsed = 0.f;
			RecoilBackVel += 24.f * Amp;
			KickRollVel += FMath::FRandRange(-1.f, 1.f) * 42.f * Amp;
			KickZVel -= 26.f * Amp;
			QueuedShakes.RemoveAt(i);
		}
	}

	if (ArtyShakeDur > 0.f && ArtyShakeElapsed < ArtyShakeDur)
	{
		ArtyShakeElapsed += Dt;
		ArtyShakePhase += Dt;
		const float Env = ArtyShakeAmp * FMath::Pow(1.f - FMath::Min(1.f, ArtyShakeElapsed / FMath::Max(0.05f, ArtyShakeDur)), 1.65f);
		const float Ph = ArtyShakePhase;
		ArtyOffPitch = Env * (1.35f * FMath::Sin(Ph * 54.f) + 0.75f * FMath::Cos(Ph * 148.f));
		ArtyOffYaw = Env * (0.95f * FMath::Cos(Ph * 47.f + 0.8f) + 0.55f * FMath::Sin(Ph * 133.f));
		ArtyOffRoll = Env * (1.85f * FMath::Sin(Ph * 41.f + 1.4f) + 0.70f * FMath::Cos(Ph * 119.f));
		ArtyOffZ = Env * (6.2f * FMath::Sin(Ph * 51.f) + 2.8f * FMath::Cos(Ph * 127.f));
		const float Mag = FMath::Sqrt(ArtyOffPitch * ArtyOffPitch + ArtyOffYaw * ArtyOffYaw + ArtyOffRoll * ArtyOffRoll);
		if (Mag > BlastShakePeakDeg) BlastShakePeakDeg = Mag;
	}
	else
	{
		ArtyOffPitch = ArtyOffYaw = ArtyOffRoll = ArtyOffZ = ArtyShakeAmp = ArtyShakeElapsed = ArtyShakeDur = 0.f;
	}
}

void APripyatSoldierPawn::GetEyeLocRot(FVector& OutLoc, FRotator& OutRot) const
{
	const FVector CurLoc = GetActorLocation();
	const float CamP = FMath::Clamp(ViewPitch + RecoilPitch + ArtyOffPitch, -85.f, 85.f);
	const float CamY = ViewYaw + RecoilYaw + ArtyOffYaw;
	const float CamR = ArtyOffRoll;
	const float BobZ = ((bGrounded && Speed2D > 40.f && !bADS) ? (FMath::Sin(BobPhase) * (bSprinting ? 2.6f : 1.5f)) : 0.f) + ArtyOffZ;
	OutLoc = FVector(CurLoc.X, CurLoc.Y, CurLoc.Z + EyeHeight + BobZ);
	OutRot = FRotator(CamP, CamY, CamR);
}

void APripyatSoldierPawn::StepPhysics(float Dt, float Fwd, float Right, bool bSprint, bool bCrouch, bool bJump)
{
	bCrouched = bCrouch;
	bSprinting = (bSprint && Fwd > 0.1f && !bADS && !bCrouch && ReloadTimeLeft <= 0.f);
	const float TargetEye = bCrouch ? 106.f : 168.f;
	EyeHeight += (TargetEye - EyeHeight) * FMath::Min(1.f, 12.f * Dt);

	const FP6NativeConfig* Cfg = CombatMgr.IsValid() ? &CombatMgr->GetConfig() : nullptr;
	const float Spd = bCrouch ? (Cfg ? Cfg->CrouchSpeed : 260.f) : (bADS ? (Cfg ? Cfg->AdsSpeed : 410.f) : (bSprinting ? (Cfg ? Cfg->SprintSpeed : 710.f) : (Cfg ? Cfg->WalkSpeed : 460.f)));

	const float Yr = FMath::DegreesToRadians(ViewYaw);
	const FVector Fx(FMath::Cos(Yr), FMath::Sin(Yr), 0.f);
	const FVector Rx(-Fx.Y, Fx.X, 0.f);
	FVector Move = Fx * Fwd + Rx * Right;
	const float MLen = Move.Size2D();
	if (MLen > 1e-4f)
	{
		Move /= MLen;
		Speed2D = Spd;
	}
	else
	{
		Speed2D = 0.f;
	}

	FVector Loc = GetActorLocation();
	if (MLen > 1e-4f)
	{
		FVector Step(Move.X * Spd * Dt, Move.Y * Spd * Dt, 0.f);
		UWorld* W = GetWorld();
		FCollisionQueryParams QP(SCENE_QUERY_STAT(P6PlayerWalk), false);
		QP.AddIgnoredActor(this);
		if (CombatMgr.IsValid()) QP.AddIgnoredActors(CombatMgr->GetAllIgnoreActorsForPlayer());
		FHitResult Hit;
		const FVector WaistStart(Loc.X, Loc.Y, Loc.Z + 95.f);
		const FVector WaistEnd(Loc.X + Step.X * 1.4f, Loc.Y + Step.Y * 1.4f, Loc.Z + 95.f);
		if (W && W->SweepSingleByChannel(Hit, WaistStart, WaistEnd, FQuat::Identity, ECC_Visibility, FCollisionShape::MakeSphere(32.f), QP))
		{
			const FVector TryPos(Loc.X + Step.X, Loc.Y + Step.Y, Loc.Z);
			const bool bPassBreach = CombatMgr.IsValid() && CombatMgr->IsPointInBreach(TryPos + FVector(0.f, 0.f, 80.f));
			if (!bPassBreach && !Hit.bStartPenetrating && FMath::Abs(Hit.ImpactNormal.Z) < 0.72f)
			{
				const FVector N2D = FVector(Hit.ImpactNormal.X, Hit.ImpactNormal.Y, 0.f).GetSafeNormal();
				const float Proj = FVector::DotProduct(Step, N2D);
				if (Proj < 0.f) Step -= N2D * Proj;
			}
			else if (!bPassBreach && Hit.bStartPenetrating)
			{
				Step = FVector::ZeroVector;
			}
		}
		Loc += Step;
	}

	if (bGrounded && Speed2D > 40.f)
	{
		BobPhase += (bSprinting ? 14.f : 9.f) * Dt;
		if (BobPhase >= NextStepPhase)
		{
			NextStepPhase += PI;
			if (CombatMgr.IsValid()) CombatMgr->PlaySound2DImmediate(FString::Printf(TEXT("footstep_%d"), FMath::RandRange(1, 4)), 0.35f, FMath::FRandRange(0.95f, 1.05f));
		}
	}

	const float Gz = GroundTraceZ(Loc.X, Loc.Y, Loc.Z);
	const bool bWasGrounded = bGrounded;
	if (bGrounded && bJump)
	{
		VerticalVel = 640.f;
		bGrounded = false;
	}
	if (bGrounded && (Gz - Loc.Z) <= 52.f && (Loc.Z - Gz) <= 42.f)
	{
		Loc.Z = Gz;
		VerticalVel = 0.f;
	}
	else
	{
		bGrounded = false;
		VerticalVel -= 1960.f * Dt;
		Loc.Z += VerticalVel * Dt;
		if (Loc.Z <= Gz)
		{
			Loc.Z = Gz;
			VerticalVel = 0.f;
			bGrounded = true;
		}
	}
	if (!bWasGrounded && bGrounded && CombatMgr.IsValid())
	{
		CombatMgr->PlaySound2DImmediate(FString::Printf(TEXT("footstep_%d"), FMath::RandRange(1, 4)), 0.45f);
	}
	SetActorLocation(Loc);
}

void APripyatSoldierPawn::SyncCameraAndViewmodel(float Dt)
{
	FVector EyeLoc;
	FRotator EyeRot;
	GetEyeLocRot(EyeLoc, EyeRot);

	const float Sdt = FMath::Clamp(Dt, 0.001f, 0.033f);
	const float KSp = 420.f, CSp = 38.f;
	auto StepSpring = [&](float& Xv, float& Vv)
	{
		Vv += (-KSp * Xv - CSp * Vv) * Sdt;
		Xv += Vv * Sdt;
		if (FMath::Abs(Xv) < 1e-4f && FMath::Abs(Vv) < 1e-3f) Xv = Vv = 0.f;
		Xv = FMath::Clamp(Xv, -2.5f, 6.5f);
	};
	StepSpring(RecoilBack, RecoilBackVel);
	StepSpring(KickRoll, KickRollVel);
	StepSpring(KickZ, KickZVel);

	float BoltBack = 0.f;
	if (BoltTimeLeft > 0.f)
	{
		const float U = (BoltTimeLeft > 0.040f) ? ((0.065f - BoltTimeLeft) / 0.025f) : (BoltTimeLeft / 0.040f);
		BoltBack = -5.4f * FMath::Clamp(U, 0.f, 1.f);
	}

	const float TargetFOV = 86.f - 22.f * ADSAlpha;
	const bool bHideForDataset = bDatasetFreeFly || bSuppressWeaponView || (CombatMgr.IsValid() && CombatMgr->IsSuppressingHudForCapture());
	const bool bShowSoldierVM = (CameraMode == EP6CameraMode::SoldierAK47) && (DownedRespawnLeft <= 0.f) && !bHideForDataset;
	ArmsComp->SetVisibility(bShowSoldierVM, true);
	AkBodyComp->SetVisibility(bShowSoldierVM, true);
	AkBoltComp->SetVisibility(bShowSoldierVM, true);
	if (!bShowSoldierVM)
	{
		AkMagAComp->SetVisibility(false, true);
		AkMagBComp->SetVisibility(false, true);
	}

	const bool bShowTP = (CameraMode != EP6CameraMode::SoldierAK47) && (DownedRespawnLeft <= 0.f);
	if (ThirdPersonBodyComp)
	{
		ThirdPersonBodyComp->SetVisibility(bShowTP, true);
		if (bShowTP)
		{
			ThirdPersonBodyComp->SetWorldLocationAndRotation(GetActorLocation(), FRotator(0.f, ViewYaw - 90.f, 0.f));
			UAnimSequence* WantSeq = nullptr;
			FString WantKey;
			if (bCrouched)
			{
				const bool bMoving = Speed2D > 20.f;
				WantSeq = bMoving ? (TpClipCrouchWalk ? TpClipCrouchWalk : TpClipCrouchIdle) : (TpClipCrouchIdle ? TpClipCrouchIdle : TpClipGunIdle);
				WantKey = bMoving ? TEXT("CrouchWalk") : TEXT("CrouchIdle");
			}
			else if (Speed2D > 20.f)
			{
				const bool bFast = bSprinting || Speed2D > 320.f;
				WantSeq = bFast ? (TpClipTacJog ? TpClipTacJog : TpClipGunWalk) : (TpClipGunWalk ? TpClipGunWalk : TpClipGunIdle);
				WantKey = bFast ? TEXT("TacJog") : TEXT("GunWalk");
			}
			else
			{
				const bool bAimPose = bADS || ViewPitch > 8.f;
				WantSeq = bAimPose ? (TpClipGunAim ? TpClipGunAim : TpClipGunIdle) : (TpClipGunIdle ? TpClipGunIdle : TpClipGunAim);
				WantKey = bAimPose ? TEXT("GunAim") : TEXT("GunIdle");
			}
			if (UPripyatSoldierAnimInstance* AnimInst = Cast<UPripyatSoldierAnimInstance>(ThirdPersonBodyComp->GetAnimInstance()))
			{
				if (WantSeq && CurrentTpClipKey != WantKey)
				{
					CurrentTpClipKey = WantKey;
					AnimInst->SetBaseClip(WantSeq, true, 1.f, 0.14f);
				}
				AnimInst->SetAimAndLod(FMath::Clamp(ViewPitch, -45.f, 55.f), 0.f, true);
			}
		}
	}

	if (CameraMode == EP6CameraMode::ReconMothership && CombatMgr.IsValid())
	{
		if (FP6MothershipSystem* MS = CombatMgr->GetMothershipSys())
		{
			CamComp->SetWorldLocationAndRotation(MS->GetWorldLoc(), MS->GetGimbalRot());
			CamComp->SetFieldOfView(MS->GetCurFOV());
			if (ReconThermalPP) ReconThermalPP->bEnabled = MS->IsThermalFLIR();
			return;
		}
	}
	else if (CameraMode == EP6CameraMode::FpvGoggles43 && CombatMgr.IsValid())
	{
		if (FP6FpvSwarmSystem* Fpv = CombatMgr->GetFpvSys())
		{
			if (ReconThermalPP) ReconThermalPP->bEnabled = false;
			if (Fpv->HasLiveGogglesDrone())
			{
				FVector FLoc;
				FRotator FRot;
				float FFov = 100.f;
				Fpv->GetGogglesCameraPose(FLoc, FRot, FFov);
				CamComp->SetWorldLocationAndRotation(FLoc, FRot);
				CamComp->SetFieldOfView(FFov);
				return;
			}
		}
	}

	if (ReconThermalPP) ReconThermalPP->bEnabled = false;
	CamComp->SetWorldLocationAndRotation(EyeLoc, EyeRot);
	CamComp->SetFieldOfView(TargetFOV);
	if (!bShowSoldierVM)
	{
		return;
	}

	auto SmoothStep = [](float X) -> float
	{
		const float C = FMath::Clamp(X, 0.f, 1.f);
		return C * C * (3.f - 2.f * C);
	};

	const float A = ADSAlpha;
	const FVector AdsLoc(34.f, -SightYCm, -SightZCm);
	float Lx = FMath::Lerp(HipLoc.X, AdsLoc.X, A) - RecoilBack;
	float Ly = FMath::Lerp(HipLoc.Y, AdsLoc.Y, A);
	float Lz = FMath::Lerp(HipLoc.Z, AdsLoc.Z, A) + KickZ * (1.f - 0.55f * A);

	const float SprintA = (bSprinting && !bADS) ? 1.f : 0.f;
	Ly += -3.5f * SprintA;
	Lz += -2.8f * SprintA;
	const float SwayY = FMath::Sin(BobPhase * 0.5f) * 0.45f * (1.f - 0.85f * A);
	const float SwayZ = FMath::Abs(FMath::Cos(BobPhase * 0.5f)) * 0.40f * (1.f - 0.85f * A);

	float PitchGun = HipRotPYR.X * (1.f - A) + (RecoilBack * 1.1f) - (10.f * SprintA);
	float YawGun = HipRotPYR.Y * (1.f - A) - (24.f * SprintA);
	float RollGun = HipRotPYR.Z * (1.f - A) + KickRoll * (1.f - 0.5f * A);

	const bool bReloading = ReloadTimeLeft > 0.f;
	float AnimPos = 0.f;
	float FrameNow = 0.f;
	if (bReloading)
	{
		const float P = FMath::Clamp(1.f - (ReloadTimeLeft / FMath::Max(0.1f, ReloadDur)), 0.f, 1.f);
		const float Env = SmoothStep(P / 0.15f) * (1.f - SmoothStep((P - 0.85f) / 0.15f));
		Lx += ReloadLoc.X * Env;
		Ly += ReloadLoc.Y * Env;
		Lz += ReloadLoc.Z * Env;
		PitchGun += ReloadRotPYR.X * Env;
		YawGun += ReloadRotPYR.Y * Env;
		RollGun += ReloadRotPYR.Z * Env;
		AnimPos = P * ReloadDur;
		FrameNow = P * 96.f;
	}

	const FTransform CamTF(EyeRot, EyeLoc);
	const FVector GunLoc = CamTF.TransformPosition(FVector(Lx, Ly + SwayY, Lz - SwayZ));
	const FRotator GunRot = CamTF.TransformRotation(FRotator(PitchGun, YawGun, RollGun).Quaternion()).Rotator();
	const FTransform GunTF(GunRot, GunLoc);

	ArmsComp->SetWorldLocationAndRotation(GunLoc, GunRot);
	if (bReloading || LastAnimPos != 0.f)
	{
		ArmsComp->SetPosition(AnimPos, false);
		ArmsComp->RefreshBoneTransforms();
		LastAnimPos = AnimPos;
	}

	auto BoneWorldTF = [&](const FName& BN, const FTransform& RelInv, float ExtraX = 0.f) -> FTransform
	{
		if (bReloading && bRigInitialized && ArmsComp->GetBoneIndex(BN) != INDEX_NONE)
		{
			const FTransform SNow = ArmsComp->GetSocketTransform(BN, RTS_Component);
			FTransform Delta = RelInv * SNow;
			if (ExtraX != 0.f)
			{
				Delta = FTransform(FVector(ExtraX, 0.f, 0.f)) * Delta;
			}
			return Delta * GunTF;
		}
		if (ExtraX != 0.f)
		{
			return FTransform(FVector(ExtraX, 0.f, 0.f)) * GunTF;
		}
		return GunTF;
	};

	const FTransform BodyTF = bReloading ? BoneWorldTF(BoneBody, RelBody) : GunTF;
	AkBodyComp->SetWorldLocationAndRotation(BodyTF.GetTranslation(), BodyTF.Rotator());

	const bool bShowMagA = (!bReloading) || (FrameNow >= 0.f && FrameNow <= 47.f);
	const bool bShowMagB = bReloading && (FrameNow >= 4.f && FrameNow <= 96.f);
	AkMagAComp->SetVisibility(bShowMagA, true);
	if (bShowMagA)
	{
		const FTransform MagATF = bReloading ? BoneWorldTF(BoneMagA, RelMagA) : GunTF;
		AkMagAComp->SetWorldLocationAndRotation(MagATF.GetTranslation(), MagATF.Rotator());
	}
	AkMagBComp->SetVisibility(bShowMagB, true);
	if (bShowMagB)
	{
		const FTransform MagBTF = BoneWorldTF(BoneMagB, RelMagB);
		AkMagBComp->SetWorldLocationAndRotation(MagBTF.GetTranslation(), MagBTF.Rotator());
	}

	if (!bReloading && BoltBack == 0.f)
	{
		AkBoltComp->SetWorldLocationAndRotation(GunLoc, GunRot);
	}
	else
	{
		const FTransform BoltTF = BoneWorldTF(BoneBolt, RelBolt, BoltBack);
		AkBoltComp->SetWorldLocationAndRotation(BoltTF.GetTranslation(), BoltTF.Rotator());
	}
}

void APripyatSoldierPawn::SpawnTracer(const FVector& StartPt, const FVector& EndPt)
{
	if (PoolTracers.Num() == 0) return;
	const FVector D = EndPt - StartPt;
	const float Dist = D.Size();
	if (Dist < 120.f) return;
	const FVector Dir = D / Dist;
	const float Head0 = 60.f;
	const float Len = FMath::Clamp(Dist * 0.45f, 380.f, 1300.f);

	AStaticMeshActor* A = PoolTracers[CursorTracer % PoolTracers.Num()].Get();
	++CursorTracer;
	if (!A) return;
	for (int32 i = ActiveTracers.Num() - 1; i >= 0; --i)
	{
		if (ActiveTracers[i].Actor.Get() == A) ActiveTracers.RemoveAt(i);
	}
	const FRotator Rot = Dir.Rotation();
	A->SetActorHiddenInGame(false);
	if (UStaticMeshComponent* SMC = A->GetStaticMeshComponent())
	{
		SMC->SetVisibility(true, true);
		SMC->SetWorldScale3D(FVector(Len / TracerBaseLenCm, TracerThickScale, TracerThickScale));
	}
	A->SetActorLocationAndRotation(StartPt + Dir * (Head0 - 0.5f * Len), Rot);
	ActiveTracers.Add({A, StartPt, Dir, Rot, Head0, Dist, Len, 42000.f});
}

void APripyatSoldierPawn::EjectBrassShell(const FVector& Loc, const FRotator& Rot)
{
	if (PoolBrass.Num() == 0) return;
	AStaticMeshActor* A = PoolBrass[CursorBrass % PoolBrass.Num()].Get();
	++CursorBrass;
	if (!A) return;
	for (int32 i = ActiveBrass.Num() - 1; i >= 0; --i)
	{
		if (ActiveBrass[i].Actor.Get() == A) ActiveBrass.RemoveAt(i);
	}
	const FTransform Wtf(Rot, Loc);
	const FVector SpLoc = Wtf.TransformPosition(FVector(4.f, 3.4f, 1.2f));
	const FVector RV = FRotationMatrix(Rot).GetScaledAxis(EAxis::Y);
	const FVector UV = FRotationMatrix(Rot).GetScaledAxis(EAxis::Z);
	const FVector FV = FRotationMatrix(Rot).GetScaledAxis(EAxis::X);
	const FVector Vel = RV * 165.f + UV * 135.f - FV * 40.f + FVector(FMath::FRandRange(-25.f, 25.f), FMath::FRandRange(-25.f, 25.f), FMath::FRandRange(20.f, 60.f));
	A->SetActorHiddenInGame(false);
	if (UStaticMeshComponent* SMC = A->GetStaticMeshComponent()) SMC->SetVisibility(true, true);
	A->SetActorLocationAndRotation(SpLoc, Rot);
	ActiveBrass.Add({A, SpLoc, Vel, Rot, FMath::FRandRange(650.f, 1100.f), 0.f, 0.85f});
}

void APripyatSoldierPawn::FireAKShot()
{
	if (ReloadTimeLeft > 0.f || FireCd > 0.f) return;
	if (MagAmmo <= 0)
	{
		FireCd = 0.22f;
		if (CombatMgr.IsValid()) CombatMgr->PlaySound2DImmediate(TEXT("empty"), 0.8f);
		if (ReserveAmmo > 0) StartReload();
		return;
	}

	--MagAmmo;
	const float FireInt = CombatMgr.IsValid() ? CombatMgr->GetConfig().FireIntervalS : 0.105f;
	FireCd = FireInt;
	BoltTimeLeft = 0.065f;
	FlashTimeLeft = 0.040f;

	const float KickMul = bADS ? 0.52f : 1.0f;
	RecoilBack = FMath::Min(5.5f, RecoilBack + 2.4f * KickMul);
	RecoilBackVel += 42.f * KickMul;
	KickRollVel += FMath::FRandRange(-1.6f, 1.6f) * 28.f * KickMul;
	KickZVel += 19.2f * KickMul;
	RecoilPitch = FMath::Min(8.5f, RecoilPitch + (bADS ? 0.55f : 1.05f));
	RecoilYaw += FMath::FRandRange(-0.45f, 0.45f) * (bADS ? 0.45f : 0.9f);
	SpreadDeg = FMath::Min(5.5f, SpreadDeg + (bADS ? 0.14f : 0.35f));

	FVector EyeLoc;
	FRotator EyeRot;
	GetEyeLocRot(EyeLoc, EyeRot);
	const FVector Dir = EyeRot.Vector();
	const FTransform GunTF(AkBodyComp->GetComponentRotation(), AkBodyComp->GetComponentLocation());
	const FVector MuzzleLoc = GunTF.TransformPosition(MuzzleLocalCm);
	const FVector StartPt = bADS ? (EyeLoc + Dir * 65.f) : MuzzleLoc;

	if (CombatMgr.IsValid())
	{
		CombatMgr->PlaySound2DImmediate(FString::Printf(TEXT("shot%d"), ShotSeq % 4), 0.85f, FMath::FRandRange(0.96f, 1.04f));
		if ((ShotSeq % 3) == 0)
		{
			CombatMgr->ScheduleSound3D(TEXT("ak_urban_echo"), EyeLoc + Dir * 2800.f, 0.08f, 0.52f, FMath::FRandRange(0.96f, 1.04f));
		}
	}
	++ShotSeq;
	++BurstCount;
	bWasFiring = true;

	EjectBrassShell(AkBodyComp->GetComponentLocation(), AkBodyComp->GetComponentRotation());
	MuzzleLightComp->SetWorldLocation(MuzzleLoc);
	MuzzleLightComp->SetIntensity(8.f);

	const FVector RayEnd = EyeLoc + Dir * 150000.f;
	FVector WorldHitLoc = RayEnd;
	bool bHasWorldHit = false;
	if (UWorld* W = GetWorld())
	{
		FCollisionQueryParams QP(SCENE_QUERY_STAT(P6AkShot), false);
		QP.AddIgnoredActor(this);
		if (CombatMgr.IsValid()) QP.AddIgnoredActors(CombatMgr->GetAllIgnoreActorsForPlayer());
		FHitResult Hit;
		if (W->LineTraceSingleByChannel(Hit, EyeLoc, RayEnd, ECC_Visibility, QP))
		{
			bHasWorldHit = true;
			WorldHitLoc = Hit.ImpactPoint;
		}
	}

	bool bHitUnit = false, bKilled = false;
	FVector UnitHitLoc;
	const float AkDmg = CombatMgr.IsValid() ? CombatMgr->GetConfig().AkDamage : 38.f;

	// Check airborne FPV drones and Mothership first before ground targets
	bool bAirHit = false;
	if (CombatMgr.IsValid())
	{
		if (FP6FpvSwarmSystem* FpvSys = CombatMgr->GetFpvSys())
		{
			int32 HitFpvIdx = -1;
			if (FpvSys->CheckRayHit(EyeLoc, WorldHitLoc, UnitHitLoc, HitFpvIdx))
			{
				bAirHit = true;
				bKilled = true;
				FpvSys->ApplyDamageToDrone(HitFpvIdx, AkDmg, true, TEXT("БОЕЦ (ВЫ)"), TEXT("АК-47"));
			}
		}
		if (!bAirHit)
		{
			if (FP6MothershipSystem* MS = CombatMgr->GetMothershipSys())
			{
				if (MS->CheckRayHit(EyeLoc, WorldHitLoc, UnitHitLoc))
				{
					bAirHit = true;
					const float PrevHP = MS->GetHP();
					MS->ApplyDamage(AkDmg, true, TEXT("БОЕЦ (ВЫ)"), TEXT("АК-47"));
					bKilled = (PrevHP > 0.f && MS->IsDowned());
				}
			}
		}
	}

	if (bAirHit)
	{
		SpawnTracer(StartPt, UnitHitLoc);
		HitMarkerTimeLeft = 0.20f;
		bKillMarker = bKilled;
		if (bKilled) ++PlayerKills;
		if (CombatMgr.IsValid()) CombatMgr->PlaySound2DImmediate(TEXT("bullet_hit"), 0.85f);
	}
	else if (CombatMgr.IsValid() && CombatMgr->DamageGarrisonRay(EyeLoc, WorldHitLoc, AkDmg, TEXT("ak47"), TEXT("БОЕЦ [АК-47]"), UnitHitLoc, bKilled, bHitUnit) && bHitUnit)
	{
		SpawnTracer(StartPt, UnitHitLoc);
		HitMarkerTimeLeft = 0.20f;
		bKillMarker = bKilled;
		if (bKilled) ++PlayerKills;
		CombatMgr->PlaySound2DImmediate(TEXT("bullet_hit"), 0.8f);
	}
	else
	{
		SpawnTracer(StartPt, bHasWorldHit ? WorldHitLoc : (EyeLoc + Dir * 18000.f));
	}

	if (MagAmmo == 0 && ReserveAmmo > 0) StartReload();
}

void APripyatSoldierPawn::StartReload()
{
	if (ReloadTimeLeft > 0.f || MagAmmo >= MagSize || ReserveAmmo <= 0) return;
	ReloadTimeLeft = ReloadDur;
	ReloadStage = 1;
	if (CombatMgr.IsValid()) CombatMgr->PlaySound2DImmediate(TEXT("reload_grab"), 0.85f);
}

void APripyatSoldierPawn::FireGP25()
{
	if (Grenades <= 0 || PoolGP25.Num() == 0) return;
	--Grenades;
	FVector EyeLoc;
	FRotator EyeRot;
	GetEyeLocRot(EyeLoc, EyeRot);
	const FVector FV = EyeRot.Vector();
	AStaticMeshActor* G = PoolGP25[CursorGP25 % PoolGP25.Num()].Get();
	++CursorGP25;
	if (!G) return;
	const FVector SpLoc = EyeLoc + FV * 55.f;
	G->SetActorHiddenInGame(false);
	if (UStaticMeshComponent* SMC = G->GetStaticMeshComponent()) SMC->SetVisibility(true, true);
	G->SetActorLocationAndRotation(SpLoc, EyeRot);
	ActiveGP25.Add({G, SpLoc, FV * 4600.f + FVector(0.f, 0.f, 360.f), 0.f});
	if (CombatMgr.IsValid()) CombatMgr->PlaySound2DImmediate(TEXT("gp25_launch"), 0.85f);
	RecoilPitch = FMath::Min(14.f, RecoilPitch + 3.2f);
}

void APripyatSoldierPawn::CallArtilleryOnCrosshair()
{
	if (!CombatMgr.IsValid()) return;
	FVector EyeLoc;
	FRotator EyeRot;
	GetEyeLocRot(EyeLoc, EyeRot);
	const FVector Dir = EyeRot.Vector();
	FVector AimPt = EyeLoc + Dir * 12000.f;

	if (UWorld* W = GetWorld())
	{
		FCollisionQueryParams QP(SCENE_QUERY_STAT(P6ArtyCall), false);
		QP.AddIgnoredActor(this);
		FHitResult Hit;
		if (W->LineTraceSingleByChannel(Hit, EyeLoc, EyeLoc + Dir * 150000.f, ECC_Visibility, QP))
		{
			AimPt = Hit.ImpactPoint;
		}
		else
		{
			AimPt.Z = CombatMgr->FastGroundZ(AimPt.X, AimPt.Y);
		}
	}
	CombatMgr->RequestFireMission(AimPt, false);
}

void APripyatSoldierPawn::UseMedkit()
{
	if (Medkits <= 0 || HP >= MaxHP) return;
	--Medkits;
	HP = FMath::Min(MaxHP, HP + 55.f);
	if (CombatMgr.IsValid())
	{
		CombatMgr->PlaySound2DImmediate(TEXT("resupply"), 0.8f);
		CombatMgr->SetStatusBanner(FString::Printf(TEXT("Аптечка (+55 HP) | Осталось: %d"), Medkits), 2.0f);
	}
}

void APripyatSoldierPawn::TickProjectiles(float Dt)
{
	for (int32 i = ActiveBrass.Num() - 1; i >= 0; --i)
	{
		FBrassShell& S = ActiveBrass[i];
		S.Elapsed += Dt;
		if (S.Elapsed >= S.Dur || !S.Actor.IsValid())
		{
			if (S.Actor.IsValid()) S.Actor->SetActorHiddenInGame(true);
			ActiveBrass.RemoveAt(i);
			continue;
		}
		S.Vel.Z -= 980.f * Dt;
		S.Loc += S.Vel * Dt;
		S.Rot.Pitch += S.SpinRate * Dt;
		S.Rot.Yaw += S.SpinRate * 0.7f * Dt;
		S.Actor->SetActorLocationAndRotation(S.Loc, S.Rot);
	}

	for (int32 i = ActiveTracers.Num() - 1; i >= 0; --i)
	{
		FFpsTracer& T = ActiveTracers[i];
		T.Head += T.Speed * Dt;
		if (T.Head >= T.MaxDist || !T.Actor.IsValid())
		{
			if (T.Actor.IsValid()) T.Actor->SetActorHiddenInGame(true);
			ActiveTracers.RemoveAt(i);
			continue;
		}
		const float CurLen = FMath::Min(T.Len, T.Head);
		const float MidD = T.Head - 0.5f * CurLen;
		const float DynThick = TracerThickScale * (1.f + FMath::Clamp(T.Head / 9000.f, 0.f, 5.5f));
		if (UStaticMeshComponent* SMC = T.Actor->GetStaticMeshComponent())
		{
			SMC->SetWorldScale3D(FVector(CurLen / TracerBaseLenCm, DynThick, DynThick));
		}
		T.Actor->SetActorLocationAndRotation(T.Start + T.Dir * MidD, T.Rot);
	}

	UWorld* W = GetWorld();
	FCollisionQueryParams QP(SCENE_QUERY_STAT(P6Gp25), false);
	QP.AddIgnoredActor(this);
	if (CombatMgr.IsValid()) QP.AddIgnoredActors(CombatMgr->GetAllIgnoreActorsForPlayer());

	for (int32 i = ActiveGP25.Num() - 1; i >= 0; --i)
	{
		FGP25Round& G = ActiveGP25[i];
		G.Elapsed += Dt;
		const FVector Next = G.Loc + G.Vel * Dt;
		G.Vel.Z -= 980.f * Dt;
		FHitResult Hit;
		bool bDet = false;
		FVector DetLoc = Next, DetNorm(0.f, 0.f, 1.f);
		UPrimitiveComponent* HitComp = nullptr;
		AActor* HitAct = nullptr;
		if (W && W->LineTraceSingleByChannel(Hit, G.Loc, Next, ECC_Visibility, QP))
		{
			bDet = true;
			DetLoc = Hit.ImpactPoint;
			DetNorm = Hit.ImpactNormal;
			HitComp = Hit.GetComponent();
			HitAct = Hit.GetActor();
		}
		const float FlZ = CombatMgr.IsValid() ? CombatMgr->FastGroundZ(Next.X, Next.Y) : 0.f;
		if (bDet || Next.Z <= FlZ + 18.f || G.Elapsed > 4.0f)
		{
			if (G.Actor.IsValid()) G.Actor->SetActorHiddenInGame(true);
			if (CombatMgr.IsValid())
			{
				CombatMgr->DetonateGP25(DetLoc, DetNorm, HitComp, HitAct, (Next - G.Loc).GetSafeNormal());
			}
			ActiveGP25.RemoveAt(i);
			continue;
		}
		G.Loc = Next;
		if (G.Actor.IsValid()) G.Actor->SetActorLocation(Next);
	}
}

void APripyatSoldierPawn::Tick(float DeltaTime)
{
	Super::Tick(DeltaTime);
	const float Dt = FMath::Clamp(DeltaTime, 0.001f, 0.05f);

	if (FireCd > 0.f) FireCd = FMath::Max(0.f, FireCd - Dt);
	if (BoltTimeLeft > 0.f) BoltTimeLeft = FMath::Max(0.f, BoltTimeLeft - Dt);
	if (HitMarkerTimeLeft > 0.f) HitMarkerTimeLeft = FMath::Max(0.f, HitMarkerTimeLeft - Dt);
	if (DamageFlashLeft > 0.f) DamageFlashLeft = FMath::Max(0.f, DamageFlashLeft - Dt);
	if (FlashTimeLeft > 0.f)
	{
		FlashTimeLeft = FMath::Max(0.f, FlashTimeLeft - Dt);
		if (FlashTimeLeft <= 0.f) MuzzleLightComp->SetIntensity(0.f);
	}

	RecoilPitch = FMath::Max(0.f, RecoilPitch - 14.f * Dt);
	RecoilYaw *= FMath::Max(0.f, 1.f - 10.f * Dt);
	SpreadDeg = FMath::Max(0.45f, SpreadDeg - 3.2f * Dt);

	if (ReloadTimeLeft > 0.f)
	{
		ReloadTimeLeft = FMath::Max(0.f, ReloadTimeLeft - Dt);
		const float P = 1.f - (ReloadTimeLeft / FMath::Max(0.01f, ReloadDur));
		if (ReloadStage == 1 && P >= 0.34f) { ReloadStage = 2; if (CombatMgr.IsValid()) CombatMgr->PlaySound2DImmediate(TEXT("reload_mag_out"), 0.85f); }
		if (ReloadStage == 2 && P >= 0.56f) { ReloadStage = 3; if (CombatMgr.IsValid()) CombatMgr->PlaySound2DImmediate(TEXT("reload_mag_in"), 0.85f); }
		if (ReloadStage == 3 && P >= 0.78f) { ReloadStage = 4; if (CombatMgr.IsValid()) CombatMgr->PlaySound2DImmediate(TEXT("reload_bolt"), 0.85f); }
		if (ReloadTimeLeft <= 0.f)
		{
			ReloadStage = 0;
			const int32 Take = FMath::Min(MagSize - MagAmmo, ReserveAmmo);
			MagAmmo += Take;
			ReserveAmmo -= Take;
		}
	}

	APlayerController* PC = Cast<APlayerController>(GetController());
	if (DownedRespawnLeft > 0.f)
	{
		DownedRespawnLeft = FMath::Max(0.f, DownedRespawnLeft - Dt);
		if (DownedRespawnLeft <= 0.f)
		{
			HP = MaxHP;
			Armor = MaxArmor * 0.5f;
			MagAmmo = MagSize;
			ApplySpawnSpot(0);
		}
	}

	float Fwd = 0.f, Right = 0.f;
	bool bSprint = false, bCrouch = false, bJump = false;

	if (PC)
	{
		Fwd = (PC->IsInputKeyDown(EKeys::W) || PC->IsInputKeyDown(EKeys::Up) ? 1.f : 0.f) -
		      (PC->IsInputKeyDown(EKeys::S) || PC->IsInputKeyDown(EKeys::Down) ? 1.f : 0.f);
		Right = (PC->IsInputKeyDown(EKeys::D) || PC->IsInputKeyDown(EKeys::Right) ? 1.f : 0.f) -
		        (PC->IsInputKeyDown(EKeys::A) || PC->IsInputKeyDown(EKeys::Left) ? 1.f : 0.f);
		bSprint = PC->IsInputKeyDown(EKeys::LeftShift);
		bCrouch = PC->IsInputKeyDown(EKeys::LeftControl) || PC->IsInputKeyDown(EKeys::C);
		bJump = PC->WasInputKeyJustPressed(EKeys::SpaceBar);

		if (PC->WasInputKeyJustPressed(EKeys::Tab))
		{
			bMouseLocked = !bMouseLocked;
			PC->bShowMouseCursor = !bMouseLocked;
			if (bMouseLocked) PC->SetInputMode(FInputModeGameOnly());
			else PC->SetInputMode(FInputModeGameAndUI());
		}
		if (PC->WasInputKeyJustPressed(EKeys::One)) SetCameraMode(EP6CameraMode::SoldierAK47);
		if (PC->WasInputKeyJustPressed(EKeys::Two) || PC->WasInputKeyJustPressed(EKeys::T)) SetCameraMode(EP6CameraMode::ReconMothership);
		if (PC->WasInputKeyJustPressed(EKeys::Three)) SetCameraMode(EP6CameraMode::FpvGoggles43);
		if ((PC->WasInputKeyJustPressed(EKeys::P) || PC->WasInputKeyJustPressed(EKeys::Pause)) && CombatMgr.IsValid())
		{
			CombatMgr->ToggleCaptureCombatPause();
			if (!CombatMgr->IsCaptureCombatPaused() && bDatasetFreeFly)
			{
				bDatasetFreeFly = false;
				VerticalVel = 0.f;
				const FVector CurL = GetActorLocation();
				SetActorLocation(FVector(CurL.X, CurL.Y, GroundTraceZ(CurL.X, CurL.Y, CurL.Z + 120.f)));
				bGrounded = true;
			}
		}
		if (PC->WasInputKeyJustPressed(EKeys::F8) && CombatMgr.IsValid())
		{
			CombatMgr->RequestDatasetCaptureFrame();
		}
		if (PC->WasInputKeyJustPressed(EKeys::M) && CombatMgr.IsValid())
		{
			if (CombatMgr->IsDatasetCaptureMode()) CombatMgr->ToggleCaptureCombatPause();
			else if (CombatMgr->GetMothershipSys()) CombatMgr->GetMothershipSys()->ToggleBotMode();
		}

		if (CombatMgr.IsValid() && CombatMgr->IsCaptureOverlayActive())
		{
			if (PC->WasInputKeyJustPressed(EKeys::V))
			{
				ToggleDatasetFreeFlyFromAnyCamera();
			}
			if (PC->WasInputKeyJustPressed(EKeys::PageUp) || PC->WasInputKeyJustPressed(EKeys::RightBracket))
			{
				StepFloorVertical(+1);
			}
			if (PC->WasInputKeyJustPressed(EKeys::PageDown) || PC->WasInputKeyJustPressed(EKeys::LeftBracket))
			{
				StepFloorVertical(-1);
			}
			if (PC->WasInputKeyJustPressed(EKeys::F9))
			{
				FVector TourLoc;
				float TourYaw = ViewYaw;
				FString TourBanner;
				if (CombatMgr->CycleDatasetTourBuilding(+1, TourLoc, TourYaw, TourBanner))
				{
					SetCameraMode(EP6CameraMode::SoldierAK47);
					SetActorLocation(TourLoc);
					ViewYaw = TourYaw;
					ViewPitch = 6.f;
					VerticalVel = 0.f;
					bGrounded = true;
					CombatMgr->SetStatusBanner(TourBanner, 4.2f);
				}
			}
		}

		if (PC->WasInputKeyJustPressed(EKeys::F5) && CombatMgr.IsValid()) CombatMgr->ReloadConfigHot();
		if (PC->WasInputKeyJustPressed(EKeys::B) && CombatMgr.IsValid()) CombatMgr->ToggleAutoBarrage();
		if (PC->WasInputKeyJustPressed(EKeys::F1)) { SetCameraMode(EP6CameraMode::SoldierAK47); ApplySpawnSpot(0); }
		if (PC->WasInputKeyJustPressed(EKeys::F2)) { SetCameraMode(EP6CameraMode::SoldierAK47); ApplySpawnSpot(1); }
		if (PC->WasInputKeyJustPressed(EKeys::F3)) { SetCameraMode(EP6CameraMode::SoldierAK47); ApplySpawnSpot(2); }
		if (PC->WasInputKeyJustPressed(EKeys::F4)) { SetCameraMode(EP6CameraMode::SoldierAK47); ApplySpawnSpot(3); }
		if (PC->WasInputKeyJustPressed(EKeys::F7) && CombatMgr.IsValid())
		{
			SetCameraMode(EP6CameraMode::SoldierAK47);
			FVector RoofLoc;
			float RoofYaw = -87.4f;
			if (CombatMgr->GetNineStoryRoofSpawn(RoofLoc, RoofYaw))
			{
				const float ExactRoofZ = GroundTraceZ(RoofLoc.X, RoofLoc.Y, RoofLoc.Z + 120.f);
				SetActorLocation(FVector(RoofLoc.X, RoofLoc.Y, FMath::Max(RoofLoc.Z, ExactRoofZ)));
				ViewYaw = RoofYaw;
				ViewPitch = -7.f;
				VerticalVel = 0.f;
				bGrounded = true;
				CombatMgr->PlaySound2DImmediate(TEXT("footstep_1"), 0.55f);
				CombatMgr->SetStatusBanner(TEXT("КРЫША 9-ЭТАЖКИ • ПАНОРАМА ВСЕХ 6 РАЙОНОВ ПРИПЯТИ"), 3.2f);
			}
		}
		if (PC->WasInputKeyJustPressed(EKeys::Escape))
		{
			if (CombatMgr.IsValid()) CombatMgr->WriteMatchReportJson(true);
			FGenericPlatformMisc::RequestExit(false);
		}

		float Dx = 0.f, Dy = 0.f;
		if (bMouseLocked) PC->GetInputMouseDelta(Dx, Dy);

		if (CameraMode == EP6CameraMode::ReconMothership && CombatMgr.IsValid())
		{
			if (FP6MothershipSystem* MS = CombatMgr->GetMothershipSys())
			{
				const float UpIn = (PC->IsInputKeyDown(EKeys::SpaceBar) ? 1.f : 0.f) - (PC->IsInputKeyDown(EKeys::LeftControl) ? 1.f : 0.f);
				const float PitchKb = (PC->IsInputKeyDown(EKeys::Up) ? 28.f : 0.f) - (PC->IsInputKeyDown(EKeys::Down) ? 28.f : 0.f);
				MS->ApplyPlayerFlightInput(Dt, Fwd, Right, UpIn, bSprint, Dx * 0.85f, Dy * 0.85f + PitchKb * Dt);
				if (PC->WasInputKeyJustPressed(EKeys::MouseScrollUp) || PC->WasInputKeyJustPressed(EKeys::Z)) MS->AdjustZoom(+1);
				if (PC->WasInputKeyJustPressed(EKeys::MouseScrollDown) || PC->WasInputKeyJustPressed(EKeys::X)) MS->AdjustZoom(-1);
				if (PC->WasInputKeyJustPressed(EKeys::F)) MS->ToggleThermalFLIR();
				if (PC->WasInputKeyJustPressed(EKeys::O))
				{
					MS->ToggleShowOpticalBoxes();
					CombatMgr->SetStatusBanner(MS->IsShowingOpticalBoxes() ? TEXT("РАМКИ ИИ: ВКЛ [O]") : TEXT("РАМКИ ИИ: СКРЫТЫ [O]"), 1.8f);
				}
				if (PC->WasInputKeyJustPressed(EKeys::Q) || (bMouseLocked && PC->WasInputKeyJustPressed(EKeys::LeftMouseButton))) MS->CallPlayerArtilleryAtCrosshair(PC);
				if (PC->WasInputKeyJustPressed(EKeys::K)) MS->LaunchPlayerFpvSalvo(PC);
				if (!CombatMgr->IsCaptureOverlayActive() && PC->WasInputKeyJustPressed(EKeys::V))
				{
					MS->AimGimbalAtWorldPoint(GetActorLocation() + FVector(0.f, 0.f, 95.f));
					if (MS->GetCurZoom() < 7.5f) MS->SetZoomImmediate(8.5f);
				}
			}
			bADS = false;
		}
		else if (CameraMode == EP6CameraMode::FpvGoggles43 && CombatMgr.IsValid())
		{
			if (FP6FpvSwarmSystem* Fpv = CombatMgr->GetFpvSys())
			{
				if (CombatMgr->IsCaptureCombatPaused())
				{
					const float UpIn = ((PC->IsInputKeyDown(EKeys::SpaceBar) || PC->IsInputKeyDown(EKeys::E)) ? 1.f : 0.f)
						- ((PC->IsInputKeyDown(EKeys::LeftControl) || PC->IsInputKeyDown(EKeys::C) || PC->IsInputKeyDown(EKeys::Q)) ? 1.f : 0.f);
					Fpv->StepPausedGogglesInput(Fwd, Right, UpIn, bSprint, Dx, Dy);
				}
				else
				{
					if (PC->WasInputKeyJustPressed(EKeys::F6)) Fpv->ToggleManualAcro();
					if (PC->WasInputKeyJustPressed(EKeys::Q)) Fpv->CycleGogglesTarget(-1);
					if (PC->WasInputKeyJustPressed(EKeys::E)) Fpv->CycleGogglesTarget(+1);
					Fpv->StepGogglesInput(Dt, Fwd, Right, Dx, Dy, PC->IsInputKeyDown(EKeys::RightMouseButton));
				}
				if (!Fpv->IsGogglesActive())
				{
					SetCameraMode(Fpv->GetReturnMode());
				}
			}
			bADS = false;
		}
		else
		{
			const bool bFreeFlyMode = bDatasetFreeFly && CombatMgr.IsValid() && CombatMgr->IsCaptureOverlayActive();
			if (bFreeFlyMode)
			{
				if (PC->WasInputKeyJustPressed(EKeys::MouseScrollUp))
				{
					DatasetFlySpeed = FMath::Clamp(DatasetFlySpeed * 1.25f, 140.f, 2600.f);
					CombatMgr->SetStatusBanner(FString::Printf(TEXT("Скорость полёта FPV: %.1f м/с"), DatasetFlySpeed * 0.01f), 1.4f);
				}
				if (PC->WasInputKeyJustPressed(EKeys::MouseScrollDown))
				{
					DatasetFlySpeed = FMath::Clamp(DatasetFlySpeed * 0.80f, 140.f, 2600.f);
					CombatMgr->SetStatusBanner(FString::Printf(TEXT("Скорость полёта FPV: %.1f м/с"), DatasetFlySpeed * 0.01f), 1.4f);
				}
			}
			else
			{
				if (PC->WasInputKeyJustPressed(EKeys::R)) StartReload();
				if (PC->WasInputKeyJustPressed(EKeys::N))
				{
					bFullAuto = !bFullAuto;
					if (CombatMgr.IsValid()) CombatMgr->SetStatusBanner(bFullAuto ? TEXT("Режим огня: АВТОМАТ (АВТ)") : TEXT("Режим огня: ОДИНОЧНЫЙ (ОД)"), 1.6f);
				}
				if (PC->WasInputKeyJustPressed(EKeys::H)) UseMedkit();
				if (PC->WasInputKeyJustPressed(EKeys::G) || PC->WasInputKeyJustPressed(EKeys::MiddleMouseButton)) FireGP25();
				if (PC->WasInputKeyJustPressed(EKeys::Q) || PC->WasInputKeyJustPressed(EKeys::Four)) CallArtilleryOnCrosshair();
				if (PC->WasInputKeyJustPressed(EKeys::X) && CombatMgr.IsValid() && CombatMgr->GetAirDefenseSys())
				{
					CombatMgr->GetAirDefenseSys()->LaunchPlayerSignalFlare(GetActorLocation());
				}
			}

			bADS = !bFreeFlyMode && bMouseLocked && PC->IsInputKeyDown(EKeys::RightMouseButton) && ReloadTimeLeft <= 0.f && DownedRespawnLeft <= 0.f;
			if (bMouseLocked && DownedRespawnLeft <= 0.f)
			{
				const float BaseSens = CombatMgr.IsValid() ? (bADS ? CombatMgr->GetConfig().AdsSens : CombatMgr->GetConfig().MouseSens) : (bADS ? 0.085f : 0.14f);
				const float Sens = BaseSens * 12.f;
				ViewYaw += Dx * Sens;
				ViewPitch = FMath::Clamp(ViewPitch + Dy * Sens, -84.f, 84.f);

				if (!bFreeFlyMode)
				{
					const bool bLmbHold = PC->IsInputKeyDown(EKeys::LeftMouseButton);
					const bool bLmbEdge = PC->WasInputKeyJustPressed(EKeys::LeftMouseButton);
					if (bFullAuto ? bLmbHold : bLmbEdge)
					{
						FireAKShot();
					}
				}
			}
		}
	}

	const bool bActivelyFiring = (CameraMode == EP6CameraMode::SoldierAK47 && PC && bMouseLocked && PC->IsInputKeyDown(EKeys::LeftMouseButton) && ReloadTimeLeft <= 0.f && MagAmmo > 0);
	if (bWasFiring && !bActivelyFiring)
	{
		if (BurstCount >= 2 && CombatMgr.IsValid()) CombatMgr->PlaySound2DImmediate(TEXT("tail"), 0.72f);
		BurstCount = 0;
		bWasFiring = false;
	}

	ADSAlpha += ((bADS ? 1.f : 0.f) - ADSAlpha) * FMath::Min(1.f, 14.f * Dt);
	if (CameraMode == EP6CameraMode::SoldierAK47 && DownedRespawnLeft <= 0.f)
	{
		if (bDatasetFreeFly && CombatMgr.IsValid() && CombatMgr->IsCaptureOverlayActive())
		{
			const float UpIn = PC
				? (((PC->IsInputKeyDown(EKeys::SpaceBar) || PC->IsInputKeyDown(EKeys::E)) ? 1.f : 0.f)
					- ((PC->IsInputKeyDown(EKeys::LeftControl) || PC->IsInputKeyDown(EKeys::C) || PC->IsInputKeyDown(EKeys::Q)) ? 1.f : 0.f))
				: 0.f;
			StepDatasetFreeFly(Dt, Fwd, Right, UpIn, bSprint);
		}
		else
		{
			StepPhysics(Dt, Fwd, Right, bSprint, bCrouch, bJump);
		}
	}

	// Crate & Rooftop Ladder check
	bNearCrate = false;
	RoofClimbPromptRu.Reset();
	if (CombatMgr.IsValid())
	{
		float NearestD = 1e9f;
		bool bNearNow = false;
		bool bCrateUsed = false;
		const bool bAutoTake = (MagAmmo + ReserveAmmo < 120) || (PC && PC->IsInputKeyDown(EKeys::E));
		if (bAutoTake && CombatMgr->TryUseNearbyCrate(GetActorLocation(), bNearNow, NearestD))
		{
			bCrateUsed = true;
			ReserveAmmo = FMath::Min(MaxReserveAmmo, ReserveAmmo + 90);
			Grenades = FMath::Min(6, Grenades + 1);
			HP = FMath::Min(MaxHP, HP + 45.f);
			Armor = FMath::Min(MaxArmor, Armor + 25.f);
			CombatMgr->PlaySound2DImmediate(TEXT("resupply"), 0.85f);
			CombatMgr->SetStatusBanner(TEXT("Ящик: +90 патр. 7.62, +1 ГП-25, +45 HP, +25 Брони!"), 2.4f);
		}
		else
		{
			bNearCrate = (NearestD <= 280.f);
		}

		if (!bCrateUsed && !bNearCrate && !bDatasetFreeFly && CameraMode == EP6CameraMode::SoldierAK47 && DownedRespawnLeft <= 0.f)
		{
			FString PromptTmp;
			FVector ClimbDest = FVector::ZeroVector;
			float ClimbYaw = ViewYaw;
			if (CombatMgr->TryFindRoofClimbTarget(GetActorLocation(), PromptTmp, ClimbDest, ClimbYaw))
			{
				RoofClimbPromptRu = PromptTmp;
				if (PC && PC->WasInputKeyJustPressed(EKeys::E))
				{
					const float ExactZ = GroundTraceZ(ClimbDest.X, ClimbDest.Y, ClimbDest.Z + 120.f);
					SetActorLocation(FVector(ClimbDest.X, ClimbDest.Y, FMath::Max(ClimbDest.Z - 10.f, ExactZ)));
					ViewYaw = ClimbYaw;
					ViewPitch = (ClimbDest.Z > GetActorLocation().Z) ? -7.f : 2.f;
					VerticalVel = 0.f;
					bGrounded = true;
					CombatMgr->PlaySound2DImmediate(TEXT("footstep_2"), 0.6f);
					CombatMgr->SetStatusBanner(PromptTmp.Contains(TEXT("Подняться"))
						? TEXT("КРЫША ДОМА • ВКЛЮЧЕН ОБЗОР ВСЕХ 6 РАЙОНОВ ПРИПЯТИ")
						: TEXT("ДВОР Р6 • ЛОКАЛЬНЫЙ БОЕВОЙ РЕЖИМ"), 2.8f);
				}
			}
		}
	}

	TickProjectiles(Dt);
	TickBlastShake(Dt);
	SyncCameraAndViewmodel(Dt);
}

FVector APripyatSoldierPawn::GetActiveCameraLocation() const
{
	return CamComp ? CamComp->GetComponentLocation() : GetActorLocation();
}

void APripyatSoldierPawn::SetSuppressWeaponView(bool bSuppress)
{
	bSuppressWeaponView = bSuppress;
	if (bSuppress)
	{
		if (ArmsComp) ArmsComp->SetVisibility(false, true);
		if (AkBodyComp) AkBodyComp->SetVisibility(false, true);
		if (AkMagAComp) AkMagAComp->SetVisibility(false, true);
		if (AkMagBComp) AkMagBComp->SetVisibility(false, true);
		if (AkBoltComp) AkBoltComp->SetVisibility(false, true);
	}
}

void APripyatSoldierPawn::GetCurrentCameraViewForCapture(FVector& OutLoc, FRotator& OutRot, float& OutFovDeg) const
{
	if (CamComp)
	{
		OutLoc = CamComp->GetComponentLocation();
		OutRot = CamComp->GetComponentRotation();
		OutFovDeg = CamComp->FieldOfView;
	}
	else
	{
		GetEyeLocRot(OutLoc, OutRot);
		OutFovDeg = 86.f;
	}
}

void APripyatSoldierPawn::StepFloorVertical(int32 FloorDelta)
{
	FVector Loc = GetActorLocation();
	const float TargetZ = Loc.Z + static_cast<float>(FloorDelta) * 305.f;
	if (!bDatasetFreeFly)
	{
		const float TraceZ = GroundTraceZ(Loc.X, Loc.Y, TargetZ + 120.f);
		Loc.Z = (FMath::Abs(TraceZ - TargetZ) <= 190.f) ? TraceZ : TargetZ;
	}
	else
	{
		Loc.Z = TargetZ;
	}
	VerticalVel = 0.f;
	bGrounded = !bDatasetFreeFly;
	SetActorLocation(Loc);
	if (CombatMgr.IsValid())
	{
		FString BK, BC;
		int32 Fl = 0;
		bool bIn = false;
		const FString Title = CombatMgr->DescribeBuildingAndFloorAt(Loc + FVector(0.f, 0.f, 120.f), BK, BC, Fl, bIn);
		CombatMgr->SetStatusBanner(FString::Printf(TEXT("%s • Этаж: %d"), *Title, Fl), 2.2f);
	}
}

void APripyatSoldierPawn::ToggleDatasetFreeFlyFromAnyCamera()
{
	if (!CombatMgr.IsValid()) return;
	if (CameraMode == EP6CameraMode::ReconMothership)
	{
		if (FP6MothershipSystem* MS = CombatMgr->GetMothershipSys())
		{
			UWorld* W = GetWorld();
			const FVector MLoc = MS->GetWorldLoc();
			const FVector RayDir = FRotationMatrix(MS->GetGimbalRot()).GetScaledAxis(EAxis::X).GetSafeNormal();
			FCollisionQueryParams QP(SCENE_QUERY_STAT(P6FreeFlyFromRecon), false);
			QP.AddIgnoredActor(this);
			QP.AddIgnoredActors(CombatMgr->GetWorldOnlyIgnoreActors());
			FHitResult Hit;
			SetCameraMode(EP6CameraMode::SoldierAK47);
			if (W && W->LineTraceSingleByChannel(Hit, MLoc + RayDir * 120.f, MLoc + RayDir * 250000.f, ECC_Visibility, QP))
			{
				FVector Dest = Hit.ImpactPoint - RayDir * 480.f;
				Dest.Z = FMath::Max(Dest.Z, CombatMgr->FastGroundZ(Dest.X, Dest.Y) + 60.f);
				SetActorLocation(Dest - FVector(0.f, 0.f, EyeHeight));
				const FRotator Look = (Hit.ImpactPoint - Dest).Rotation();
				ViewYaw = Look.Yaw;
				ViewPitch = FMath::Clamp(Look.Pitch, -84.f, 84.f);
			}
		}
		else
		{
			SetCameraMode(EP6CameraMode::SoldierAK47);
		}
		bDatasetFreeFly = true;
		VerticalVel = 0.f;
		bGrounded = false;
	}
	else if (CameraMode == EP6CameraMode::FpvGoggles43)
	{
		FVector FLoc = GetActorLocation() + FVector(0.f, 0.f, EyeHeight);
		FRotator FRot(ViewPitch, ViewYaw, 0.f);
		float FFov = 100.f;
		if (FP6FpvSwarmSystem* Fpv = CombatMgr->GetFpvSys())
		{
			Fpv->GetGogglesCameraPose(FLoc, FRot, FFov);
		}
		SetCameraMode(EP6CameraMode::SoldierAK47);
		SetActorLocation(FLoc - FVector(0.f, 0.f, EyeHeight));
		ViewYaw = FRot.Yaw;
		ViewPitch = FMath::Clamp(FRot.Pitch, -84.f, 84.f);
		bDatasetFreeFly = true;
		VerticalVel = 0.f;
		bGrounded = false;
	}
	else
	{
		bDatasetFreeFly = !bDatasetFreeFly;
		VerticalVel = 0.f;
		bGrounded = !bDatasetFreeFly;
	}
	CombatMgr->SetStatusBanner(bDatasetFreeFly
		? TEXT("СВОБОДНЫЙ ПОЛЁТ FPV [V]: WASD + E/Пробел вверх + Q/Ctrl вниз + Колесо=скорость • [F8] Скриншот")
		: TEXT("КАМЕРА: ПЕШКОМ ПО ЗДАНИЯМ И УЛИЦАМ (WASD + [PgUp/PgDn] этажи)"), 3.4f);
}

void APripyatSoldierPawn::StepDatasetFreeFly(float Dt, float Fwd, float Right, float UpIn, bool bBoost)
{
	bCrouched = false;
	bSprinting = bBoost;
	const float Spd = bBoost ? FMath::Max(1200.f, DatasetFlySpeed * 2.25f) : DatasetFlySpeed;
	const FRotator Rot(ViewPitch, ViewYaw, 0.f);
	const FVector Fx = Rot.Vector();
	const FVector Rx = FRotationMatrix(FRotator(0.f, ViewYaw, 0.f)).GetScaledAxis(EAxis::Y);
	FVector Dir = Fx * Fwd + Rx * Right + FVector::UpVector * UpIn;
	if (!Dir.IsNearlyZero())
	{
		Dir.Normalize();
		Speed2D = Spd;
		FVector Loc = GetActorLocation() + Dir * Spd * Dt;
		const float GroundFloor = (CombatMgr.IsValid() ? CombatMgr->FastGroundZ(Loc.X, Loc.Y) : -45.f) - 110.f;
		if (Loc.Z < GroundFloor) Loc.Z = GroundFloor;
		SetActorLocation(Loc);
	}
	else
	{
		Speed2D = 0.f;
	}
}

void APripyatSoldierPawn::SetCameraMode(EP6CameraMode NewMode)
{
	if (CameraMode == NewMode) return;
	if (!CombatMgr.IsValid())
	{
		CameraMode = EP6CameraMode::SoldierAK47;
		return;
	}
	FP6MothershipSystem* MS = CombatMgr->GetMothershipSys();
	FP6FpvSwarmSystem* Fpv = CombatMgr->GetFpvSys();

	if (NewMode == EP6CameraMode::FpvGoggles43)
	{
		if (!Fpv || !Fpv->EnterGoggles(true, CameraMode)) return;
		if (MS) MS->SetReconCamActive(false);
		CameraMode = EP6CameraMode::FpvGoggles43;
		CombatMgr->UpdateSkeletalWarmHighlight(false, true);
		return;
	}
	if (CameraMode == EP6CameraMode::FpvGoggles43 && Fpv && Fpv->HasLiveGogglesDrone())
	{
		Fpv->ExitGoggles(false);
	}
	if (NewMode == EP6CameraMode::ReconMothership)
	{
		if (!MS || !MS->IsDeployed())
		{
			CombatMgr->SetStatusBanner(TEXT("БПЛА-МАТКА НА ВОССТАНОВЛЕНИИ..."), 2.0f);
			return;
		}
		CameraMode = EP6CameraMode::ReconMothership;
		MS->SetReconCamActive(true);
		MS->AimGimbalAtP6Center();
		MS->UpdateOpticalDetectionsForVerify(1440, 900);
		CombatMgr->UpdateSkeletalWarmHighlight(MS->IsThermalFLIR(), true);
		CombatMgr->PlaySound2DImmediate(TEXT("recon_link_on"), 0.7f);
		return;
	}

	if (CameraMode == EP6CameraMode::ReconMothership)
	{
		if (MS) MS->SetReconCamActive(false);
		CombatMgr->PlaySound2DImmediate(TEXT("recon_link_off"), 0.65f);
	}
	CameraMode = EP6CameraMode::SoldierAK47;
	CombatMgr->UpdateSkeletalWarmHighlight(false, true);
}

void APripyatSoldierPawn::SetThirdPersonWarmHighlight(bool bEnableWarm)
{
	if (!ThirdPersonBodyComp) return;
	if (bEnableWarm && TpWarmMat)
	{
		for (int32 m = 0; m < ThirdPersonBodyComp->GetNumMaterials(); ++m)
		{
			ThirdPersonBodyComp->SetMaterial(m, TpWarmMat);
		}
	}
	else if (!bEnableWarm)
	{
		ThirdPersonBodyComp->EmptyOverrideMaterials();
	}
}

void APripyatSoldierPawn::ApplyIncomingDamage(float RawDmg, const FVector& SourceLoc, const FString& WeaponRu)
{
	if (DownedRespawnLeft > 0.f || RawDmg <= 0.f) return;
	const float AbsArmor = FMath::Min(Armor, RawDmg * 0.52f);
	Armor -= AbsArmor;
	HP -= (RawDmg - AbsArmor);
	if (CombatMgr.IsValid() && (CombatMgr->IsPlayerHuntTestMode() || CombatMgr->IsHunterPpo80TestMode()) && HP < 25.f)
	{
		HP = 25.f;
	}
	DamageFlashLeft = 0.35f;
	if (CombatMgr.IsValid()) CombatMgr->PlaySound2DImmediate(TEXT("hurt"), 0.78f);
	TriggerArtilleryBlastShake(SourceLoc, 6, false);
	if (HP <= 0.f)
	{
		HP = 0.f;
		DownedRespawnLeft = 3.5f;
		if (CombatMgr.IsValid())
		{
			CombatMgr->SetStatusBanner(TEXT("БОЕЦ РАНЕН! ПЕРЕГРУППИРОВКА ЧЕРЕЗ 3.5 с..."), 3.2f);
			CombatMgr->AddKillFeedExternal(TEXT("БПЛА-МАТКА PPO"), WeaponRu, TEXT("ВЫВЕДЕН"), TEXT("БОЕЦ (ВЫ)"), false, true, false);
		}
	}
}

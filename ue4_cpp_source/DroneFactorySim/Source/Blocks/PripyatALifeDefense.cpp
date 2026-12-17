#include "PripyatALifeDefense.h"
#include "PripyatP6CombatManager.h"
#include "PripyatMothershipPPO.h"
#include "PripyatFpvKamikaze.h"
#include "PripyatSoldierAnimInstance.h"

#include "Animation/AnimSequence.h"
#include "Animation/SkeletalMeshActor.h"
#include "Components/PointLightComponent.h"
#include "Components/SkeletalMeshComponent.h"
#include "Components/StaticMeshComponent.h"
#include "Engine/PointLight.h"
#include "Engine/StaticMesh.h"
#include "Engine/StaticMeshActor.h"
#include "Engine/World.h"
#include "Materials/MaterialInterface.h"
#include "NavigationPath.h"
#include "NavigationSystem.h"

namespace
{
	static constexpr float SK_YAW_OFFSET_DEG = -90.f;
	static constexpr float STAIR_CLIMB_SPEED_CM_S = 360.f;

	static FString PickSafeMoveClip(const FString& WantClip, const TMap<FString, UAnimSequence*>& ClipMap)
	{
		if (WantClip == TEXT("WalkCarry") || WantClip == TEXT("TacSlide") || WantClip == TEXT("CombatDash") || WantClip == TEXT("ClimbVault"))
		{
			return ClipMap.Contains(TEXT("TacJog")) ? TEXT("TacJog") : TEXT("Jog");
		}
		return ClipMap.Contains(WantClip) ? WantClip : TEXT("Jog");
	}

	static bool SegmentIntersectsBox2D(const FVector2D& A, const FVector2D& B, float MinX, float MinY, float MaxX, float MaxY)
	{
		float T0 = 0.f;
		float T1 = 1.f;
		const FVector2D D = B - A;
		auto Clip = [&](float P, float Q) -> bool
		{
			if (FMath::Abs(P) < 1e-5f)
			{
				return Q >= 0.f;
			}
			const float R = Q / P;
			if (P < 0.f)
			{
				if (R > T1) return false;
				if (R > T0) T0 = R;
			}
			else
			{
				if (R < T0) return false;
				if (R < T1) T1 = R;
			}
			return true;
		};
		return Clip(-D.X, A.X - MinX) && Clip(D.X, MaxX - A.X) && Clip(-D.Y, A.Y - MinY) && Clip(D.Y, MaxY - A.Y);
	}

	static float RandG(float Mean, float Std)
	{
		const float U1 = FMath::Max(1e-5f, FMath::FRand());
		const float U2 = FMath::FRand();
		return Mean + Std * FMath::Sqrt(-2.f * FMath::Loge(U1)) * FMath::Cos(2.f * PI * U2);
	}
}

void FP6InfantryALifeSystem::Init(APripyatP6CombatManager* InMgr)
{
	Mgr = InMgr;
	MeshSamurai = LoadObject<USkeletalMesh>(nullptr, TEXT("/Game/Pripyat2009/P6Infantry/SK_P6_Soldier_Samurai.SK_P6_Soldier_Samurai"));
	MeshGunner = LoadObject<USkeletalMesh>(nullptr, TEXT("/Game/Pripyat2009/P6Infantry/SK_P6_Soldier_AAGunner.SK_P6_Soldier_AAGunner"));
	CachedWarmMat = LoadObject<UMaterialInterface>(nullptr, TEXT("/Game/Pripyat2009/DefenseKit/M_Def_Tracer_Warm.M_Def_Tracer_Warm"));
	if (Mgr)
	{
		Mgr->KeepAssetAlive(MeshSamurai);
		Mgr->KeepAssetAlive(MeshGunner);
		Mgr->KeepAssetAlive(CachedWarmMat);
	}

	struct FAnimSpec { const TCHAR* Name; const TCHAR* Path; bool bLoop; float RefSpd; };
	static const FAnimSpec Specs[] = {
		{TEXT("Idle"),         TEXT("/Game/Pripyat2009/P6Infantry/Anims/A_P6_Idle.A_P6_Idle"),                 true,   0.f},
		{TEXT("Walk"),         TEXT("/Game/Pripyat2009/P6Infantry/Anims/A_P6_Walk.A_P6_Walk"),                 true, 150.f},
		{TEXT("Jog"),          TEXT("/Game/Pripyat2009/P6Infantry/Anims/A_P6_Jog.A_P6_Jog"),                   true, 350.f},
		{TEXT("Sprint"),       TEXT("/Game/Pripyat2009/P6Infantry/Anims/A_P6_Sprint.A_P6_Sprint"),             true, 550.f},
		{TEXT("CrouchIdle"),   TEXT("/Game/Pripyat2009/P6Infantry/Anims/A_P6_CrouchIdle.A_P6_CrouchIdle"),     true,   0.f},
		{TEXT("CrouchWalk"),   TEXT("/Game/Pripyat2009/P6Infantry/Anims/A_P6_CrouchWalk.A_P6_CrouchWalk"),     true, 120.f},
		{TEXT("Crawl"),        TEXT("/Game/Pripyat2009/P6Infantry/Anims/A_P6_Crawl.A_P6_Crawl"),               true,  60.f},
		{TEXT("Death"),        TEXT("/Game/Pripyat2009/P6Infantry/Anims/A_P6_Death.A_P6_Death"),               false,  0.f},
		{TEXT("HitReact"),     TEXT("/Game/Pripyat2009/P6Infantry/Anims/A_P6_HitReact.A_P6_HitReact"),         false,  0.f},
		{TEXT("HitReactHead"), TEXT("/Game/Pripyat2009/P6Infantry/Anims/A_P6_HitReactHead.A_P6_HitReactHead"), false,  0.f},
		{TEXT("GunIdle"),      TEXT("/Game/Pripyat2009/P6Infantry/Anims/A_P6_GunIdle.A_P6_GunIdle"),           true,   0.f},
		{TEXT("GunAim"),       TEXT("/Game/Pripyat2009/P6Infantry/Anims/A_P6_GunAim.A_P6_GunAim"),             true,   0.f},
		{TEXT("GunWalk"),      TEXT("/Game/Pripyat2009/P6Infantry/Anims/A_P6_GunWalk.A_P6_GunWalk"),           true, 150.f},
		{TEXT("Shoot"),        TEXT("/Game/Pripyat2009/P6Infantry/Anims/A_P6_Shoot.A_P6_Shoot"),               false,  0.f},
		{TEXT("Reload"),       TEXT("/Game/Pripyat2009/P6Infantry/Anims/A_P6_Reload.A_P6_Reload"),             false,  0.f},
		{TEXT("AAOperate"),    TEXT("/Game/Pripyat2009/P6Infantry/Anims/A_P6_AAOperate.A_P6_AAOperate"),       true,   0.f},
		{TEXT("AAReload"),     TEXT("/Game/Pripyat2009/P6Infantry/Anims/A_P6_AAReload.A_P6_AAReload"),         false,  0.f},
		{TEXT("PatrolWalk"),   TEXT("/Game/Pripyat2009/P6Infantry/Anims/A_P6_PatrolWalk.A_P6_PatrolWalk"),     true, 165.f},
		{TEXT("TacAdvance"),   TEXT("/Game/Pripyat2009/P6Infantry/Anims/A_P6_TacAdvance.A_P6_TacAdvance"),     true, 185.f},
		{TEXT("WalkCarry"),    TEXT("/Game/Pripyat2009/P6Infantry/Anims/A_P6_WalkCarry.A_P6_WalkCarry"),       true, 155.f},
		{TEXT("TacJog"),       TEXT("/Game/Pripyat2009/P6Infantry/Anims/A_P6_TacJog.A_P6_TacJog"),             true, 345.f},
		{TEXT("CombatDash"),   TEXT("/Game/Pripyat2009/P6Infantry/Anims/A_P6_CombatDash.A_P6_CombatDash"),     false,540.f},
		{TEXT("CombatRoll"),   TEXT("/Game/Pripyat2009/P6Infantry/Anims/A_P6_CombatRoll.A_P6_CombatRoll"),     false,410.f},
		{TEXT("TacSlide"),     TEXT("/Game/Pripyat2009/P6Infantry/Anims/A_P6_TacSlide.A_P6_TacSlide"),         true, 470.f},
		{TEXT("ClimbVault"),   TEXT("/Game/Pripyat2009/P6Infantry/Anims/A_P6_ClimbVault.A_P6_ClimbVault"),     false,  0.f},
		{TEXT("GetUp"),        TEXT("/Game/Pripyat2009/P6Infantry/Anims/A_P6_GetUp.A_P6_GetUp"),             false,  0.f},
		{TEXT("ParapetWatch"), TEXT("/Game/Pripyat2009/P6Infantry/Anims/A_P6_ParapetWatch.A_P6_ParapetWatch"), true,   0.f},
	};
	for (const FAnimSpec& S : Specs)
	{
		if (UAnimSequence* Seq = LoadObject<UAnimSequence>(nullptr, S.Path))
		{
			if (Mgr) Mgr->KeepAssetAlive(Seq);
			Clips.Add(FString(S.Name), Seq);
			ClipLooping.Add(FString(S.Name), S.bLoop);
			if (S.RefSpd > 0.f) ClipRefSpeed.Add(FString(S.Name), S.RefSpd);
		}
	}
	Reset();
}

void FP6InfantryALifeSystem::Reset()
{
	Agents.Reset();
	HotZones.Reset();
	AKShotsFired = 0;
	ALifeRelocations = 0;
	ALifePatrolMoves = 0;
	FireCursor = 0;
	PatrolCursor = 0;
	NextPatrolCheckT = 6.0f;
	LastAKSfxT = -10.f;

	if (!Mgr) return;
	FP6ScenarioData& Scen = Mgr->GetScenarioMut();
	const FP6NativeConfig& Cfg = Mgr->GetConfig();

	const TCHAR* SlotClips[6] = {TEXT("TacJog"), TEXT("Jog"), TEXT("TacAdvance"), TEXT("CrouchWalk"), TEXT("PatrolWalk"), TEXT("Walk")};
	int32 AAIdx = 0;
	int32 InfIdx = 0;

	for (int32 i = 0; i < Scen.Units.Num(); ++i)
	{
		FP6GarrisonUnit& U = Scen.Units[i];
		if (!U.bIsSkeletal || U.Cls != TEXT("soldier")) continue;

		FSoldierAgent Ag;
		Ag.UnitIdx = i;
		Ag.Actor = Cast<ASkeletalMeshActor>(U.BodyActor.Get());
		Ag.MagAmmo = Cfg.AKMag;
		Ag.SpareMags = Cfg.AKSpareMags;
		Ag.NextPatrolTime = FMath::FRandRange(Cfg.PatrolMinS * 0.65f, Cfg.PatrolMaxS * 0.65f);
		Ag.NextIdleLookTime = FMath::FRandRange(1.5f, 4.5f);
		Ag.CurrentSpeedCmS = 0.f;
		Ag.Stance = ETacticalStance::Standing;
		Ag.PostTargetLoc = U.BaseLoc;
		Ag.PostTargetYaw = U.YawDeg;
		Ag.PostSurface = U.Surface;
		Ag.PostBKey = U.BKey;
		Ag.PostWinNorm = U.WindowNormal2D;

		const bool bPickupCrew = (U.CrewRole == TEXT("pickup_gunner"));
		const bool bAACrew = (U.CrewRole == TEXT("aa_crew"));

		if (Cfg.bNorthernDispersalOnStart && !bPickupCrew)
		{
			// Start at Northern Entry & queue staggered movement to post
			U.SpawnLoc = U.NorthSpawnLoc;
			U.YawDeg = U.NorthSpawnYaw;
			Ag.YawDeg = U.NorthSpawnYaw;
			Ag.TargetYawDeg = U.NorthSpawnYaw;
			Ag.bPostToMount = bAACrew;
			Ag.bHasPendingSlot = true;

			if (bAACrew)
			{
				Ag.MoveDelay = 0.20f + static_cast<float>(AAIdx % 12) * 0.65f + FMath::FRandRange(0.f, 0.35f);
				Ag.SpeedCmS = FMath::FRandRange(450.f, 520.f);
				Ag.MoveClip = ((AAIdx % 2 == 0) && Clips.Contains(TEXT("Sprint"))) ? TEXT("Sprint") : TEXT("TacJog");
				++AAIdx;
			}
			else
			{
				Ag.MoveDelay = 1.40f + static_cast<float>(InfIdx % 20) * 1.15f + FMath::FRandRange(0.f, 0.6f);
				const FString CandC(SlotClips[InfIdx % 6]);
				Ag.MoveClip = Clips.Contains(CandC) ? CandC : TEXT("Jog");
				if (Ag.MoveClip == TEXT("CrouchWalk") || Ag.MoveClip == TEXT("PatrolWalk") || Ag.MoveClip == TEXT("WalkCarry"))
					Ag.SpeedCmS = FMath::FRandRange(165.f, 215.f);
				else if (Ag.MoveClip == TEXT("TacAdvance"))
					Ag.SpeedCmS = FMath::FRandRange(210.f, 265.f);
				else
					Ag.SpeedCmS = FMath::FRandRange(350.f, 440.f);
				++InfIdx;
			}

			Ag.State = ESoldierState::Idle;
			SyncTransform(Ag, U.SpawnLoc);
			PlayBaseClip(Ag, TEXT("GunIdle"), 1.f, 0.05f);
		}
		else
		{
			Ag.State = ESoldierState::OnPost;
			Ag.YawDeg = U.YawDeg;
			Ag.TargetYawDeg = U.YawDeg;
			SyncTransform(Ag, U.SpawnLoc);
			if (bPickupCrew || bAACrew)
			{
				Ag.bAAOperating = true;
				if (Ag.Actor.IsValid() && MeshGunner)
				{
					if (USkeletalMeshComponent* SKC = Ag.Actor->GetSkeletalMeshComponent())
					{
						SKC->SetSkeletalMesh(MeshGunner);
						SKC->bEnableUpdateRateOptimizations = true;
						SKC->SetAnimationMode(EAnimationMode::AnimationBlueprint);
						SKC->SetAnimInstanceClass(UPripyatSoldierAnimInstance::StaticClass());
						Ag.bUsingGunnerMesh = true;
					}
				}
				PlayBaseClip(Ag, TEXT("AAOperate"), 1.f, 0.05f);
			}
			else
			{
				PlayBaseClip(Ag, (U.Surface == TEXT("ground")) ? TEXT("GunIdle") : TEXT("ParapetWatch"), 1.f, 0.05f);
			}
		}

		Agents.Add(Ag);
	}
}

UPripyatSoldierAnimInstance* FP6InfantryALifeSystem::GetOrInitAnimInst(FSoldierAgent& Ag)
{
	if (!Ag.Actor.IsValid()) return nullptr;
	USkeletalMeshComponent* SKC = Ag.Actor->GetSkeletalMeshComponent();
	if (!SKC) return nullptr;
	UPripyatSoldierAnimInstance* AnimInst = Cast<UPripyatSoldierAnimInstance>(SKC->GetAnimInstance());
	if (!AnimInst)
	{
		SKC->VisibilityBasedAnimTickOption = EVisibilityBasedAnimTickOption::AlwaysTickPose;
		SKC->bEnableUpdateRateOptimizations = true;
		SKC->SetAnimationMode(EAnimationMode::AnimationBlueprint);
		SKC->SetAnimInstanceClass(UPripyatSoldierAnimInstance::StaticClass());
		SKC->InitAnim(true);
		AnimInst = Cast<UPripyatSoldierAnimInstance>(SKC->GetAnimInstance());
	}
	if (AnimInst)
	{
		AnimInst->SetFallbackAndGripClips(Clips.FindRef(TEXT("GunIdle")), Clips.FindRef(TEXT("GunIdle")));
	}
	return AnimInst;
}

void FP6InfantryALifeSystem::PlayBaseClip(FSoldierAgent& Ag, const FString& ClipKey, float PlayRate, float BlendDur)
{
	if (!Ag.Actor.IsValid()) return;
	UAnimSequence* const* SeqPtr = Clips.Find(ClipKey);
	if (!SeqPtr || !(*SeqPtr) || !IsValid(*SeqPtr)) return;

	const bool bLoop = ClipLooping.FindRef(ClipKey);
	if (UPripyatSoldierAnimInstance* AnimInst = GetOrInitAnimInst(Ag))
	{
		Ag.CurClip = ClipKey;
		AnimInst->SetBaseClip(*SeqPtr, bLoop, PlayRate, BlendDur, -1.f);
		return;
	}

	if (Ag.CurClip == ClipKey && FMath::Abs(PlayRate - 1.f) < 0.08f) return;
	Ag.CurClip = ClipKey;
	if (USkeletalMeshComponent* SKC = Ag.Actor->GetSkeletalMeshComponent())
	{
		SKC->OverrideAnimationData(*SeqPtr, bLoop, true, bLoop ? FMath::FRandRange(0.f, 1.2f) : 0.f, PlayRate);
	}
}

void FP6InfantryALifeSystem::PlayUpperClip(FSoldierAgent& Ag, const FString& ClipKey, bool bLoop, float PlayRate, float Weight, float BlendInS, float BlendOutS)
{
	UAnimSequence* const* SeqPtr = Clips.Find(ClipKey);
	if (!SeqPtr || !(*SeqPtr) || !IsValid(*SeqPtr)) return;
	if (UPripyatSoldierAnimInstance* AnimInst = GetOrInitAnimInst(Ag))
	{
		AnimInst->PlayUpperOverlay(*SeqPtr, bLoop, PlayRate, Weight, BlendInS, BlendOutS);
	}
}

void FP6InfantryALifeSystem::ClearUpperClip(FSoldierAgent& Ag, float BlendOutS)
{
	if (UPripyatSoldierAnimInstance* AnimInst = GetOrInitAnimInst(Ag))
	{
		AnimInst->ClearUpperOverlay(BlendOutS);
	}
}

void FP6InfantryALifeSystem::PlayClip(FSoldierAgent& Ag, const FString& ClipKey, float PlayRate)
{
	PlayBaseClip(Ag, ClipKey, PlayRate, 0.18f);
}

FVector FP6InfantryALifeSystem::GetMuzzleWorldLoc(const FSoldierAgent& Ag, const FVector& FallbackEye, const FVector& AimDir) const
{
	if (Ag.bFullDetailLod && Ag.Actor.IsValid())
	{
		if (USkeletalMeshComponent* SKC = Ag.Actor->GetSkeletalMeshComponent())
		{
			const FVector HandLoc = SKC->GetBoneLocation(TEXT("hand_r"), EBoneSpaces::WorldSpace);
			if (!HandLoc.IsNearlyZero() && FVector::DistSquared(HandLoc, FallbackEye) <= 220.f * 220.f)
			{
				return HandLoc + AimDir * 44.f;
			}
		}
	}
	return FallbackEye + AimDir * 45.f;
}

void FP6InfantryALifeSystem::SyncTransform(const FSoldierAgent& Ag, const FVector& Loc)
{
	if (!Ag.Actor.IsValid()) return;
	Ag.Actor->SetActorLocationAndRotation(Loc, FRotator(0.f, Ag.YawDeg + SK_YAW_OFFSET_DEG, 0.f));
}

void FP6InfantryALifeSystem::SetGunnerMode(int32 SoldierUnitIdx, bool bGunner, bool bReloadingAA)
{
	for (FSoldierAgent& Ag : Agents)
	{
		if (Ag.UnitIdx != SoldierUnitIdx) continue;
		Ag.bAAOperating = bGunner;
		Ag.bAAReloadingPose = bReloadingAA;
		if (Ag.Actor.IsValid())
		{
			USkeletalMesh* WantMesh = (bGunner && MeshGunner) ? MeshGunner : MeshSamurai;
			if (WantMesh && Ag.bUsingGunnerMesh != bGunner)
			{
				if (USkeletalMeshComponent* SKC = Ag.Actor->GetSkeletalMeshComponent())
				{
					SKC->SetSkeletalMesh(WantMesh);
					SKC->VisibilityBasedAnimTickOption = EVisibilityBasedAnimTickOption::AlwaysTickPose;
					SKC->bEnableUpdateRateOptimizations = true;
					SKC->SetAnimationMode(EAnimationMode::AnimationBlueprint);
					SKC->SetAnimInstanceClass(UPripyatSoldierAnimInstance::StaticClass());
					SKC->InitAnim(true);
					if (UPripyatSoldierAnimInstance* NewInst = Cast<UPripyatSoldierAnimInstance>(SKC->GetAnimInstance()))
					{
						NewInst->SetFallbackAndGripClips(Clips.FindRef(TEXT("GunIdle")), Clips.FindRef(TEXT("GunIdle")));
					}
				}
				Ag.bUsingGunnerMesh = bGunner;
				Ag.CurClip.Reset();
			}
		}
		if (!bGunner) PlayBaseClip(Ag, TEXT("GunIdle"), 1.f, 0.18f);
		break;
	}
}

void FP6InfantryALifeSystem::SyncGunnerPoseToMount(int32 SoldierUnitIdx, const FVector& StandLoc, float AimYawDeg, bool bReloadingAA, bool bFiringAA)
{
	if (!Mgr) return;
	FP6ScenarioData& Scen = Mgr->GetScenarioMut();
	if (!Scen.Units.IsValidIndex(SoldierUnitIdx) || !Scen.Units[SoldierUnitIdx].bAlive) return;

	for (FSoldierAgent& Ag : Agents)
	{
		if (Ag.UnitIdx != SoldierUnitIdx || Ag.State != ESoldierState::OnPost) continue;
		SetGunnerMode(SoldierUnitIdx, true, bReloadingAA);
		Scen.Units[SoldierUnitIdx].SpawnLoc = StandLoc;
		Scen.Units[SoldierUnitIdx].YawDeg = AimYawDeg;
		Ag.TargetYawDeg = AimYawDeg;
		Ag.YawDeg = AimYawDeg;
		SyncTransform(Ag, StandLoc);
		PlayBaseClip(Ag, bReloadingAA ? TEXT("AAReload") : TEXT("AAOperate"), bFiringAA ? 1.25f : 1.0f, 0.14f);
		break;
	}
}

bool FP6InfantryALifeSystem::IsMountManned(int32 MountUnitIdx, float SimTime) const
{
	if (!Mgr) return false;
	const FP6ScenarioData& Scen = Mgr->GetScenario();
	for (const FSoldierAgent& Ag : Agents)
	{
		if (!Scen.Units.IsValidIndex(Ag.UnitIdx)) continue;
		const FP6GarrisonUnit& Crew = Scen.Units[Ag.UnitIdx];
		if (Crew.AssignedMountId == MountUnitIdx)
		{
			return !Ag.bPausedInTest && Crew.bAlive && (SimTime >= Crew.SuppressedUntil) && (Ag.State == ESoldierState::OnPost);
		}
	}
	return false;
}

void FP6InfantryALifeSystem::SetHalfPersonnelPaused(bool bEnable)
{
	if (!Mgr) return;
	const FP6ScenarioData& Scen = Mgr->GetScenario();
	int32 CrewOrd = 0;
	int32 RifleOrd = 0;
	for (FSoldierAgent& Ag : Agents)
	{
		bool bPauseThis = false;
		if (Scen.Units.IsValidIndex(Ag.UnitIdx))
		{
			const FP6GarrisonUnit& U = Scen.Units[Ag.UnitIdx];
			const bool bIsCrew = (U.CrewRole == TEXT("aa_crew") || U.CrewRole == TEXT("pickup_gunner"));
			bPauseThis = bEnable && (bIsCrew ? ((CrewOrd++ % 2) == 1) : ((RifleOrd++ % 2) == 1));
		}
		Ag.bPausedInTest = bPauseThis;
		if (bPauseThis)
		{
			Ag.BurstLeft = 0;
			Ag.Path.Reset();
			Ag.bHasPendingSlot = false;
			Ag.CurrentSpeedCmS = 0.f;
			Ag.State = ESoldierState::OnPost;
			PlayBaseClip(Ag, TEXT("GunIdle"), 0.0f, 0.05f);
		}
	}
}

bool FP6InfantryALifeSystem::IsUnitPausedInTest(int32 UnitIdx) const
{
	if (!Mgr) return false;
	const FP6ScenarioData& Scen = Mgr->GetScenario();
	for (const FSoldierAgent& Ag : Agents)
	{
		if (!Ag.bPausedInTest) continue;
		if (Ag.UnitIdx == UnitIdx) return true;
		if (Scen.Units.IsValidIndex(Ag.UnitIdx) && Scen.Units[Ag.UnitIdx].AssignedMountId == UnitIdx) return true;
	}
	return false;
}

int32 FP6InfantryALifeSystem::GetPausedPersonnelCount() const
{
	int32 Cnt = 0;
	for (const FSoldierAgent& Ag : Agents)
	{
		if (Ag.bPausedInTest) ++Cnt;
	}
	return Cnt;
}

FVector FP6InfantryALifeSystem::ComputeBuildingInteriorShaftXY(const FString& BKey, const FVector& DoorLoc, const FVector& ElevatedLoc) const
{
	if (!Mgr)
	{
		return FVector(DoorLoc.X, DoorLoc.Y, 0.f);
	}
	const FP6ScenarioData& Scen = Mgr->GetScenario();
	if (const FP6BuildingDesc* B = Scen.Buildings.Find(BKey))
	{
		const float PadX = FMath::Min(280.f, FMath::Max(40.f, (B->BoxMax.X - B->BoxMin.X) * 0.25f));
		const float PadY = FMath::Min(280.f, FMath::Max(40.f, (B->BoxMax.Y - B->BoxMin.Y) * 0.25f));
		const float MinX = B->BoxMin.X + PadX;
		const float MaxX = B->BoxMax.X - PadX;
		const float MinY = B->BoxMin.Y + PadY;
		const float MaxY = B->BoxMax.Y - PadY;

		FVector Anchor = FMath::Lerp(DoorLoc, B->CenterWorld, 0.55f);
		Anchor = FMath::Lerp(Anchor, ElevatedLoc, 0.25f);
		const float ShaftX = (MinX <= MaxX) ? FMath::Clamp(Anchor.X, MinX, MaxX) : B->CenterWorld.X;
		const float ShaftY = (MinY <= MaxY) ? FMath::Clamp(Anchor.Y, MinY, MaxY) : B->CenterWorld.Y;
		return FVector(ShaftX, ShaftY, 0.f);
	}
	const FVector MidShaft = FMath::Lerp(DoorLoc, ElevatedLoc, 0.6f);
	return FVector(MidShaft.X, MidShaft.Y, 0.f);
}

bool FP6InfantryALifeSystem::FindNavOrStreetPath(const FVector& Start, const FVector& Goal, TArray<FVector>& OutPath)
{
	OutPath.Reset();
	if (!Mgr)
	{
		OutPath.Add(Start);
		OutPath.Add(Goal);
		return true;
	}

	const FVector GroundStart(Start.X, Start.Y, Mgr->FastGroundZ(Start.X, Start.Y));
	const FVector GroundGoal(Goal.X, Goal.Y, Mgr->FastGroundZ(Goal.X, Goal.Y));

	if (FVector::Dist2D(GroundStart, GroundGoal) <= 180.f)
	{
		OutPath.Add(GroundStart);
		OutPath.Add(GroundGoal);
		return true;
	}

	UWorld* W = Mgr->GetWorldSafe();
	if (W && PathBudgetThisFrame < 6)
	{
		++PathBudgetThisFrame;
		if (UNavigationSystemV1* NavSys = FNavigationSystem::GetCurrent<UNavigationSystemV1>(W))
		{
			FNavLocation NavStartLoc(GroundStart);
			FNavLocation NavGoalLoc(GroundGoal);
			const FVector QueryExtent(360.f, 360.f, 260.f);
			const FVector UseStart = NavSys->ProjectPointToNavigation(GroundStart, NavStartLoc, QueryExtent) ? NavStartLoc.Location : GroundStart;
			const FVector UseGoal = NavSys->ProjectPointToNavigation(GroundGoal, NavGoalLoc, QueryExtent) ? NavGoalLoc.Location : GroundGoal;

			if (UNavigationPath* NP = NavSys->FindPathToLocationSynchronously(W, UseStart, UseGoal))
			{
				const int32 NumPts = NP->PathPoints.Num();
				if (NumPts >= 2 && (!NP->IsPartial() || FVector::Dist2D(NP->PathPoints.Last(), GroundGoal) <= 450.f))
				{
					OutPath.Reserve(NumPts + 1);
					for (int32 pIdx = 0; pIdx < NumPts; ++pIdx)
					{
						FVector Pt = NP->PathPoints[pIdx];
						Pt.Z = Mgr->FastGroundZ(Pt.X, Pt.Y);
						OutPath.Add(Pt);
					}
					if (FVector::Dist2D(OutPath.Last(), GroundGoal) > 60.f)
					{
						OutPath.Add(GroundGoal);
					}
					return true;
				}
			}
		}
	}

	// Obstacle-aware street corner detour fallback (avoids cutting straight through building AABBs)
	OutPath.Add(GroundStart);
	const FP6ScenarioData& Scen = Mgr->GetScenario();
	const FVector2D A2(GroundStart.X, GroundStart.Y);
	const FVector2D B2(GroundGoal.X, GroundGoal.Y);

	float BestHitDist = 1e12f;
	FVector DetourPt = FVector::ZeroVector;
	bool bNeedDetour = false;

	for (const auto& BKv : Scen.Buildings)
	{
		const FP6BuildingDesc& BDesc = BKv.Value;
		const float HitMinX = BDesc.BoxMin.X - 130.f;
		const float HitMaxX = BDesc.BoxMax.X + 130.f;
		const float HitMinY = BDesc.BoxMin.Y - 130.f;
		const float HitMaxY = BDesc.BoxMax.Y + 130.f;
		if (!SegmentIntersectsBox2D(A2, B2, HitMinX, HitMinY, HitMaxX, HitMaxY))
		{
			continue;
		}
		const float Pad = 195.f;
		const FVector2D Corners[4] = {
			FVector2D(BDesc.BoxMin.X - Pad, BDesc.BoxMin.Y - Pad),
			FVector2D(BDesc.BoxMax.X + Pad, BDesc.BoxMin.Y - Pad),
			FVector2D(BDesc.BoxMin.X - Pad, BDesc.BoxMax.Y + Pad),
			FVector2D(BDesc.BoxMax.X + Pad, BDesc.BoxMax.Y + Pad)
		};
		float BestCornerCost = 1e12f;
		FVector2D ChosenCorner = Corners[0];
		for (int32 cIdx = 0; cIdx < 4; ++cIdx)
		{
			const float Cost = FVector2D::Distance(A2, Corners[cIdx]) + FVector2D::Distance(Corners[cIdx], B2);
			if (Cost < BestCornerCost)
			{
				BestCornerCost = Cost;
				ChosenCorner = Corners[cIdx];
			}
		}
		const float DistFromStart = FVector2D::Distance(A2, FVector2D(BDesc.CenterWorld.X, BDesc.CenterWorld.Y));
		if (DistFromStart < BestHitDist)
		{
			BestHitDist = DistFromStart;
			DetourPt = FVector(ChosenCorner.X, ChosenCorner.Y, Mgr->FastGroundZ(ChosenCorner.X, ChosenCorner.Y));
			bNeedDetour = true;
		}
	}

	if (bNeedDetour)
	{
		OutPath.Add(DetourPt);
	}
	OutPath.Add(GroundGoal);
	return true;
}

bool FP6InfantryALifeSystem::DispatchAgentToPos(FSoldierAgent& Ag, const FVector& GoalLoc, float GoalYaw, const FString& GoalSurface, const FString& GoalBKey, const FVector& GoalEntry, float SpeedCmS, float DelayS, const FString& MoveClip, bool bRelocate)
{
	if (!Mgr) return false;
	FP6ScenarioData& Scen = Mgr->GetScenarioMut();
	if (!Scen.Units.IsValidIndex(Ag.UnitIdx)) return false;
	FP6GarrisonUnit& U = Scen.Units[Ag.UnitIdx];

	Ag.PostTargetLoc = GoalLoc;
	Ag.PostTargetYaw = GoalYaw;
	Ag.PostSurface = GoalSurface;
	Ag.PostBKey = GoalBKey;
	Ag.SpeedCmS = SpeedCmS;
	Ag.MoveDelay = DelayS;
	Ag.MoveClip = PickSafeMoveClip(MoveClip, Clips);
	Ag.bRelocateMode = bRelocate;

	// If currently elevated in window/roof, descend stairs inside stairwell shaft before running on ground
	if ((U.Surface == TEXT("window") || U.Surface == TEXT("roof")) &&
		(GoalSurface == TEXT("ground") || GoalBKey != U.BKey || FVector::Dist2D(U.SpawnLoc, GoalLoc) > 1200.f))
	{
		Ag.State = ESoldierState::DescendStairs;
		Ag.Stance = ETacticalStance::Standing;
		Ag.BurstLeft = 0;
		Ag.bHiddenInStairwell = false;
		Ag.ClimbFrom = U.SpawnLoc;
		Ag.StairDoorExterior = FVector(U.BldgEntryLoc.X, U.BldgEntryLoc.Y, Mgr->FastGroundZ(U.BldgEntryLoc.X, U.BldgEntryLoc.Y));
		Ag.StairShaftInsideXY = ComputeBuildingInteriorShaftXY(U.BKey, Ag.StairDoorExterior, U.SpawnLoc);
		Ag.ClimbTo = Ag.StairDoorExterior;
		Ag.ClimbElapsed = 0.f;
		Ag.ClimbDur = FMath::Max(2.2f, 0.9f + FMath::Abs(Ag.ClimbFrom.Z - Ag.StairDoorExterior.Z) / 280.f);
		Ag.bPostDescendHasSlot = true;
		PlayBaseClip(Ag, TEXT("TacAdvance"), 1.05f, 0.14f);
		return true;
	}

	U.SpawnLoc.Z = Mgr->FastGroundZ(U.SpawnLoc.X, U.SpawnLoc.Y);
	const FVector NavGoal = (GoalSurface == TEXT("ground"))
		? FVector(GoalLoc.X, GoalLoc.Y, Mgr->FastGroundZ(GoalLoc.X, GoalLoc.Y))
		: FVector(GoalEntry.X, GoalEntry.Y, Mgr->FastGroundZ(GoalEntry.X, GoalEntry.Y));
	if (!FindNavOrStreetPath(U.SpawnLoc, NavGoal, Ag.Path)) return false;
	Ag.PathIdx = 1;
	Ag.bHasPendingSlot = (GoalSurface != TEXT("ground"));
	Ag.State = bRelocate ? ESoldierState::Relocate : ESoldierState::Move;
	return true;
}

bool FP6InfantryALifeSystem::IsInHotZone(const FVector& Pt) const
{
	const float SimT = Mgr ? Mgr->GetSimTime() : 0.f;
	for (const FExplosionHotZone& H : HotZones)
	{
		if (SimT < H.ExpiresAt && FVector::Dist2D(Pt, H.Loc) <= H.RadiusCm) return true;
	}
	return false;
}

bool FP6InfantryALifeSystem::PickSafeTacticalSlot(const FSoldierAgent& Ag, bool bRequireAirCover, int32& OutSlotIdx) const
{
	if (!Mgr) return false;
	const FP6ScenarioData& Scen = Mgr->GetScenario();
	const TArray<FP6TacticalSlot>& Slots = Scen.TacticalSlots;
	if (Slots.Num() == 0) return false;

	const FVector CurLoc = Scen.Units[Ag.UnitIdx].SpawnLoc;
	float BestScore = -1e9f;
	int32 BestIdx = -1;
	const int32 Step = FMath::Max(1, Slots.Num() / 18);
	const int32 StartOff = FMath::RandRange(0, Slots.Num() - 1);

	for (int32 k = 0; k < 18; ++k)
	{
		const int32 SIdx = (StartOff + k * Step) % Slots.Num();
		const FP6TacticalSlot& S = Slots[SIdx];
		if (bRequireAirCover && !S.bAirCover && S.Surface == TEXT("ground")) continue;
		if (IsInHotZone(S.Loc)) continue;
		if (Mgr->IsPointInBreach(S.Loc + FVector(0.f, 0.f, 75.f))) continue;
		const float D = FVector::Dist(CurLoc, S.Loc);
		if (D < 900.f || D > 14000.f) continue;

		bool bClaimed = false;
		for (const FSoldierAgent& Other : Agents)
		{
			if (Other.UnitIdx == Ag.UnitIdx || !Scen.Units[Other.UnitIdx].bAlive) continue;
			if (FVector::DistSquared(Scen.Units[Other.UnitIdx].SpawnLoc, S.Loc) < 230.f * 230.f ||
				FVector::DistSquared(Other.PostTargetLoc, S.Loc) < 230.f * 230.f)
			{
				bClaimed = true;
				break;
			}
		}
		if (bClaimed) continue;

		const float Score = (S.bAirCover ? 2500.f : 0.f) - FMath::Abs(D - 3600.f);
		if (Score > BestScore)
		{
			BestScore = Score;
			BestIdx = SIdx;
		}
	}
	OutSlotIdx = BestIdx;
	return BestIdx >= 0;
}

void FP6InfantryALifeSystem::NotifyExplosionHotZone(const FVector& Loc, float RadiusCm, float DurationS)
{
	if (!Mgr) return;
	const float SimT = Mgr->GetSimTime();
	FExplosionHotZone Hz;
	Hz.Loc = Loc;
	Hz.RadiusCm = RadiusCm;
	Hz.ExpiresAt = SimT + DurationS;
	HotZones.Add(Hz);
	if (HotZones.Num() > 18) HotZones.RemoveAt(0);

	FP6ScenarioData& Scen = Mgr->GetScenarioMut();
	int32 RelocsThisBlast = 0;
	for (FSoldierAgent& Ag : Agents)
	{
		if (Ag.bPausedInTest) continue;
		if (!Scen.Units.IsValidIndex(Ag.UnitIdx) || !Scen.Units[Ag.UnitIdx].bAlive) continue;
		FP6GarrisonUnit& U = Scen.Units[Ag.UnitIdx];
		if (U.CrewRole == TEXT("pickup_gunner")) continue;
		if (Ag.State == ESoldierState::DeadLinger || Ag.State == ESoldierState::EvadeRoll || Ag.State == ESoldierState::Relocate) continue;
		if (FVector::Dist(U.SpawnLoc, Loc) > RadiusCm) continue;

		int32 NewSlot = -1;
		if (PickSafeTacticalSlot(Ag, true, NewSlot))
		{
			const FP6TacticalSlot& S = Scen.TacticalSlots[NewSlot];
			// Play brief combat roll/dash/slide before moving
			SetGunnerMode(Ag.UnitIdx, false, false);
			Ag.State = ESoldierState::EvadeRoll;
			Ag.EvadeTimer = 1.15f;
			Ag.PendingSlotIdx = NewSlot;
			Ag.PostTargetLoc = S.Loc;
			Ag.PostTargetYaw = S.YawDeg;
			Ag.PostSurface = S.Surface;
			Ag.PostBKey = S.BKey;
			Ag.bHasPendingSlot = true;

			const TCHAR* EvClips[3] = {TEXT("TacJog"), TEXT("CrouchWalk"), TEXT("CombatRoll")};
			ClearUpperClip(Ag, 0.08f);
			Ag.TargetAimPitchDeg = 0.f;
			Ag.Stance = ETacticalStance::Standing;
			PlayBaseClip(Ag, EvClips[Ag.UnitIdx % 3], 1.15f, 0.12f);
			++ALifeRelocations;
			if (++RelocsThisBlast >= 4) break;
		}
	}
}

void FP6InfantryALifeSystem::NotifyUnitDamaged(int32 UnitIdx, bool bHeadArea)
{
	if (!Mgr) return;
	FP6ScenarioData& Scen = Mgr->GetScenarioMut();
	if (!Scen.Units.IsValidIndex(UnitIdx) || !Scen.Units[UnitIdx].bAlive) return;

	for (FSoldierAgent& Ag : Agents)
	{
		if (Ag.UnitIdx != UnitIdx || Ag.State == ESoldierState::DeadLinger || Ag.bPausedInTest) continue;
		if (Ag.bAAOperating) break;
		Ag.BurstLeft = 0;
		Ag.CoverDuckTimer = FMath::Max(Ag.CoverDuckTimer, 1.35f);
		Ag.AimPrepTimer = 0.f;
		if (Ag.State == ESoldierState::OnPost)
		{
			Ag.Stance = ETacticalStance::CrouchedCover;
			PlayBaseClip(Ag, TEXT("CrouchIdle"), 1.f, 0.15f);
		}
		PlayUpperClip(Ag, bHeadArea ? TEXT("HitReactHead") : TEXT("HitReact"), false, 1.12f, 0.96f, 0.05f, 0.22f);
		break;
	}
}

void FP6InfantryALifeSystem::NotifyUnitKilled(int32 UnitIdx)
{
	if (!Mgr) return;
	FP6ScenarioData& Scen = Mgr->GetScenarioMut();
	for (FSoldierAgent& Ag : Agents)
	{
		if (Ag.UnitIdx != UnitIdx) continue;
		Ag.State = ESoldierState::DeadLinger;
		Ag.DeathLingerLeft = Ag.bHiddenInStairwell ? 0.1f : 4.5f;
		Ag.TargetAimPitchDeg = 0.f;
		Ag.TargetLookYawDeg = 0.f;
		SetGunnerMode(UnitIdx, false, false);
		ClearUpperClip(Ag, 0.06f);
		if (Ag.Actor.IsValid() && Scen.Units.IsValidIndex(UnitIdx))
		{
			if (Ag.bHiddenInStairwell)
			{
				Ag.Actor->SetActorHiddenInGame(true);
			}
			else
			{
				Ag.Actor->SetActorHiddenInGame(false);
				SyncTransform(Ag, Scen.Units[UnitIdx].SpawnLoc);
				PlayBaseClip(Ag, TEXT("Death"), 1.0f, 0.10f);
			}
		}
		break;
	}
}

void FP6InfantryALifeSystem::SetSkeletalWarmHighlight(bool bEnableWarm)
{
	UMaterialInterface* WarmMat = bEnableWarm ? CachedWarmMat : nullptr;
	for (FSoldierAgent& Ag : Agents)
	{
		if (!Ag.Actor.IsValid()) continue;
		USkeletalMeshComponent* SKC = Ag.Actor->GetSkeletalMeshComponent();
		if (!SKC) continue;
		if (bEnableWarm && WarmMat)
		{
			for (int32 m = 0; m < SKC->GetNumMaterials(); ++m) SKC->SetMaterial(m, WarmMat);
		}
		else if (!bEnableWarm)
		{
			SKC->EmptyOverrideMaterials();
		}
	}
}

int32 FP6InfantryALifeSystem::GetMovingAgentCount() const
{
	int32 Cnt = 0;
	for (const FSoldierAgent& Ag : Agents)
	{
		if (Ag.State == ESoldierState::Move || Ag.State == ESoldierState::Relocate ||
			Ag.State == ESoldierState::ClimbStairs || Ag.State == ESoldierState::DescendStairs ||
			Ag.State == ESoldierState::EvadeRoll)
		{
			++Cnt;
		}
	}
	return Cnt;
}

void FP6InfantryALifeSystem::TickAgentMovement(FSoldierAgent& Ag, float Dt)
{
	FP6ScenarioData& Scen = Mgr->GetScenarioMut();
	FP6GarrisonUnit& U = Scen.Units[Ag.UnitIdx];

	if (!Ag.bDispersalStarted && Ag.State == ESoldierState::Idle && Ag.bHasPendingSlot)
	{
		Ag.MoveDelay -= Dt;
		if (Ag.MoveDelay <= 0.f)
		{
			Ag.bDispersalStarted = true;
			DispatchAgentToPos(Ag, U.BaseLoc, Ag.PostTargetYaw, U.Surface, U.BKey, U.BldgEntryLoc, Ag.SpeedCmS, 0.f, Ag.MoveClip, false);
		}
		return;
	}

	if (Ag.State == ESoldierState::EvadeRoll)
	{
		Ag.EvadeTimer -= Dt;
		if (Ag.EvadeTimer <= 0.f)
		{
			FVector Entry = U.BldgEntryLoc;
			if (Scen.TacticalSlots.IsValidIndex(Ag.PendingSlotIdx)) Entry = Scen.TacticalSlots[Ag.PendingSlotIdx].EntryLoc;
			const FString RelocClip = ((Ag.UnitIdx % 2 == 0) && Clips.Contains(TEXT("Sprint"))) ? TEXT("Sprint") : TEXT("TacJog");
			const float RelocSpd = (RelocClip == TEXT("Sprint")) ? FMath::FRandRange(485.f, 535.f) : FMath::FRandRange(420.f, 470.f);
			if (!DispatchAgentToPos(Ag, Ag.PostTargetLoc, Ag.PostTargetYaw, Ag.PostSurface, Ag.PostBKey, Entry, RelocSpd, 0.f, RelocClip, true))
			{
				Ag.State = ESoldierState::OnPost;
			}
		}
		return;
	}

	if (Ag.State == ESoldierState::DescendStairs)
	{
		Ag.ClimbElapsed += Dt;
		const float Alpha = FMath::Clamp(Ag.ClimbElapsed / FMath::Max(0.2f, Ag.ClimbDur), 0.f, 1.f);
		const FVector InsideEdge(FMath::Lerp(Ag.StairShaftInsideXY.X, Ag.ClimbFrom.X, 0.72f), FMath::Lerp(Ag.StairShaftInsideXY.Y, Ag.ClimbFrom.Y, 0.72f), Ag.ClimbFrom.Z);
		const FVector ShaftTop(Ag.StairShaftInsideXY.X, Ag.StairShaftInsideXY.Y, Ag.ClimbFrom.Z);
		const FVector ShaftBot(Ag.StairShaftInsideXY.X, Ag.StairShaftInsideXY.Y, Ag.StairDoorExterior.Z);

		if (Alpha < 0.14f)
		{
			const float T = Alpha / 0.14f;
			U.SpawnLoc = FMath::Lerp(Ag.ClimbFrom, InsideEdge, T);
			Ag.bHiddenInStairwell = false;
			if (Ag.Actor.IsValid()) Ag.Actor->SetActorHiddenInGame(false);
			PlayBaseClip(Ag, TEXT("TacAdvance"), 1.05f, 0.14f);
		}
		else if (Alpha < 0.84f)
		{
			const float T = (Alpha - 0.14f) / 0.70f;
			U.SpawnLoc = FMath::Lerp(ShaftTop, ShaftBot, T);
			Ag.bHiddenInStairwell = true;
			if (Ag.Actor.IsValid()) Ag.Actor->SetActorHiddenInGame(true);
		}
		else
		{
			const float T = (Alpha - 0.84f) / 0.16f;
			U.SpawnLoc = FMath::Lerp(ShaftBot, Ag.StairDoorExterior, T);
			U.SpawnLoc.Z = Mgr->FastGroundZ(U.SpawnLoc.X, U.SpawnLoc.Y);
			Ag.bHiddenInStairwell = false;
			if (Ag.Actor.IsValid()) Ag.Actor->SetActorHiddenInGame(false);
			PlayBaseClip(Ag, TEXT("TacJog"), 1.05f, 0.14f);
		}

		const FVector Delta2D = Ag.StairDoorExterior - Ag.ClimbFrom;
		if (Delta2D.Size2D() > 15.f)
		{
			Ag.TargetYawDeg = FMath::RadiansToDegrees(FMath::Atan2(Delta2D.Y, Delta2D.X));
		}

		if (Alpha >= 1.f)
		{
			Ag.bHiddenInStairwell = false;
			if (Ag.Actor.IsValid()) Ag.Actor->SetActorHiddenInGame(false);
			U.Surface = TEXT("ground");
			U.SpawnLoc = Ag.StairDoorExterior;
			FVector Entry = U.BldgEntryLoc;
			if (Scen.TacticalSlots.IsValidIndex(Ag.PendingSlotIdx)) Entry = Scen.TacticalSlots[Ag.PendingSlotIdx].EntryLoc;
			const FString NextRelocClip = ((Ag.UnitIdx % 2 == 0) && Clips.Contains(TEXT("Sprint"))) ? TEXT("Sprint") : TEXT("TacJog");
			if (!DispatchAgentToPos(Ag, Ag.PostTargetLoc, Ag.PostTargetYaw, Ag.PostSurface, Ag.PostBKey, Entry, 480.f, 0.f, NextRelocClip, true))
			{
				Ag.State = ESoldierState::OnPost;
			}
		}
		return;
	}

	if (Ag.State == ESoldierState::ClimbStairs)
	{
		Ag.ClimbElapsed += Dt;
		const float Alpha = FMath::Clamp(Ag.ClimbElapsed / FMath::Max(0.2f, Ag.ClimbDur), 0.f, 1.f);
		const FVector ShaftBot(Ag.StairShaftInsideXY.X, Ag.StairShaftInsideXY.Y, Ag.StairDoorExterior.Z);
		const FVector ShaftTop(Ag.StairShaftInsideXY.X, Ag.StairShaftInsideXY.Y, Ag.PostTargetLoc.Z);
		const FVector InsidePostEdge(FMath::Lerp(Ag.StairShaftInsideXY.X, Ag.PostTargetLoc.X, 0.72f), FMath::Lerp(Ag.StairShaftInsideXY.Y, Ag.PostTargetLoc.Y, 0.72f), Ag.PostTargetLoc.Z);

		if (Alpha < 0.16f)
		{
			const float T = Alpha / 0.16f;
			U.SpawnLoc = FMath::Lerp(Ag.StairDoorExterior, ShaftBot, T);
			U.SpawnLoc.Z = Mgr->FastGroundZ(U.SpawnLoc.X, U.SpawnLoc.Y);
			Ag.bHiddenInStairwell = false;
			if (Ag.Actor.IsValid()) Ag.Actor->SetActorHiddenInGame(false);
			PlayBaseClip(Ag, TEXT("TacJog"), 1.05f, 0.14f);
			const FVector EnterDir = ShaftBot - Ag.StairDoorExterior;
			if (EnterDir.Size2D() > 10.f) Ag.TargetYawDeg = FMath::RadiansToDegrees(FMath::Atan2(EnterDir.Y, EnterDir.X));
		}
		else if (Alpha < 0.88f)
		{
			const float T = (Alpha - 0.16f) / 0.72f;
			U.SpawnLoc = FMath::Lerp(ShaftBot, ShaftTop, T);
			Ag.bHiddenInStairwell = true;
			if (Ag.Actor.IsValid()) Ag.Actor->SetActorHiddenInGame(true);
		}
		else
		{
			const float T = (Alpha - 0.88f) / 0.12f;
			U.SpawnLoc = FMath::Lerp(InsidePostEdge, Ag.PostTargetLoc, T);
			Ag.bHiddenInStairwell = false;
			if (Ag.Actor.IsValid()) Ag.Actor->SetActorHiddenInGame(false);
			PlayBaseClip(Ag, TEXT("TacAdvance"), 1.05f, 0.14f);
			const FVector ExitDir = Ag.PostTargetLoc - InsidePostEdge;
			if (ExitDir.Size2D() > 10.f) Ag.TargetYawDeg = FMath::RadiansToDegrees(FMath::Atan2(ExitDir.Y, ExitDir.X));
		}

		if (Alpha >= 1.f)
		{
			Ag.bHiddenInStairwell = false;
			if (Ag.Actor.IsValid()) Ag.Actor->SetActorHiddenInGame(false);
			U.Surface = Ag.PostSurface;
			U.BKey = Ag.PostBKey;
			U.BaseLoc = Ag.PostTargetLoc;
			U.SpawnLoc = Ag.PostTargetLoc;
			U.YawDeg = Ag.PostTargetYaw;
			Ag.TargetYawDeg = Ag.PostTargetYaw;
			Ag.State = ESoldierState::OnPost;
			Ag.Stance = ETacticalStance::Standing;
			Ag.CurrentSpeedCmS = 0.f;
			Ag.bHasPendingSlot = false;
			if (Ag.bPostToMount)
			{
				SetGunnerMode(Ag.UnitIdx, true, false);
				PlayBaseClip(Ag, TEXT("AAOperate"), 1.f, 0.16f);
			}
			else
			{
				PlayBaseClip(Ag, (Ag.PostSurface == TEXT("ground")) ? TEXT("GunIdle") : TEXT("ParapetWatch"), 1.f, 0.18f);
			}
		}
		return;
	}

	if (Ag.State == ESoldierState::Move || Ag.State == ESoldierState::Relocate)
	{
		const bool bHipCombat = (Ag.Stance == ETacticalStance::HipFireMove);
		const float TargetMoveSpd = bHipCombat ? FMath::Min(Ag.SpeedCmS, 185.f) : Ag.SpeedCmS;
		Ag.CurrentSpeedCmS = FMath::FInterpTo(Ag.CurrentSpeedCmS, TargetMoveSpd, Dt, 5.2f);

		FString ClipUse = bHipCombat
			? (Clips.Contains(TEXT("GunWalk")) ? TEXT("GunWalk") : TEXT("TacAdvance"))
			: PickSafeMoveClip(Ag.MoveClip, Clips);
		const float RefSpd = ClipRefSpeed.FindRef(ClipUse);
		const float Rate = (RefSpd > 50.f) ? FMath::Clamp(Ag.CurrentSpeedCmS / RefSpd, 0.65f, 1.45f) : 1.0f;
		PlayBaseClip(Ag, ClipUse, Rate, 0.18f);

		if (!Ag.Path.IsValidIndex(Ag.PathIdx))
		{
			if (Ag.bHasPendingSlot && Ag.PostSurface != TEXT("ground"))
			{
				Ag.State = ESoldierState::ClimbStairs;
				Ag.Stance = ETacticalStance::Standing;
				Ag.bHiddenInStairwell = false;
				Ag.StairDoorExterior = FVector(U.SpawnLoc.X, U.SpawnLoc.Y, Mgr->FastGroundZ(U.SpawnLoc.X, U.SpawnLoc.Y));
				Ag.StairShaftInsideXY = ComputeBuildingInteriorShaftXY(Ag.PostBKey, Ag.StairDoorExterior, Ag.PostTargetLoc);
				Ag.ClimbFrom = Ag.StairDoorExterior;
				Ag.ClimbTo = Ag.PostTargetLoc;
				Ag.ClimbElapsed = 0.f;
				Ag.ClimbDur = FMath::Max(2.2f, 0.9f + FMath::Abs(Ag.PostTargetLoc.Z - Ag.StairDoorExterior.Z) / 280.f);
				PlayBaseClip(Ag, TEXT("TacJog"), 1.05f, 0.16f);
			}
			else
			{
				U.Surface = Ag.PostSurface;
				U.BKey = Ag.PostBKey;
				U.BaseLoc = Ag.PostTargetLoc;
				U.SpawnLoc = Ag.PostTargetLoc;
				U.YawDeg = Ag.PostTargetYaw;
				Ag.TargetYawDeg = Ag.PostTargetYaw;
				Ag.State = ESoldierState::OnPost;
				Ag.Stance = ETacticalStance::Standing;
				Ag.CurrentSpeedCmS = 0.f;
				Ag.bHasPendingSlot = false;
				PlayBaseClip(Ag, TEXT("GunIdle"), 1.f, 0.20f);
			}
			return;
		}

		const FVector GoalPt = Ag.Path[Ag.PathIdx];
		FVector Diff = GoalPt - U.SpawnLoc;
		const float Step = FMath::Max(40.f, Ag.CurrentSpeedCmS) * Dt;
		if (Diff.Size() <= Step + 35.f)
		{
			U.SpawnLoc = GoalPt;
			++Ag.PathIdx;
		}
		else
		{
			const FVector Dir = Diff.GetSafeNormal();
			U.SpawnLoc += Dir * Step;
			U.SpawnLoc.Z = Mgr->FastGroundZ(U.SpawnLoc.X, U.SpawnLoc.Y);
			if (!bHipCombat && Diff.Size2D() > 10.f)
			{
				Ag.TargetYawDeg = FMath::RadiansToDegrees(FMath::Atan2(Dir.Y, Dir.X));
			}
		}
	}
}

void FP6InfantryALifeSystem::TickAgentAKCombat(FSoldierAgent& Ag, float Dt, float SimTime, bool bAllowTraceThisFrame)
{
	if (!Mgr || Ag.State == ESoldierState::DeadLinger || Ag.State == ESoldierState::EvadeRoll ||
		Ag.State == ESoldierState::ClimbStairs || Ag.State == ESoldierState::DescendStairs || Ag.bHiddenInStairwell)
	{
		return;
	}
	FP6ScenarioData& Scen = Mgr->GetScenarioMut();
	FP6GarrisonUnit& U = Scen.Units[Ag.UnitIdx];
	if (Ag.bAAOperating)
	{
		// Free surviving crewmen to fight with AK-47 if their AA mount was destroyed
		if (U.AssignedMountId >= 0 && Scen.Units.IsValidIndex(U.AssignedMountId) && !Scen.Units[U.AssignedMountId].bAlive)
		{
			SetGunnerMode(Ag.UnitIdx, false, false);
		}
		else
		{
			return;
		}
	}

	const bool bIsMoving = (Ag.State == ESoldierState::Move || Ag.State == ESoldierState::Relocate);
	if (Ag.CoverDuckTimer > 0.f) Ag.CoverDuckTimer = FMath::Max(0.f, Ag.CoverDuckTimer - Dt);
	if (Ag.AimPrepTimer > 0.f) Ag.AimPrepTimer = FMath::Max(0.f, Ag.AimPrepTimer - Dt);

	// 1) Suppressed by artillery/explosions -> drop into crouched cover immediately
	if (SimTime < U.SuppressedUntil)
	{
		Ag.BurstLeft = 0;
		Ag.TargetAimPitchDeg = 0.f;
		if (!bIsMoving && Ag.State == ESoldierState::OnPost)
		{
			Ag.Stance = ETacticalStance::CrouchedCover;
			Ag.CoverDuckTimer = FMath::Max(Ag.CoverDuckTimer, 0.9f);
			PlayBaseClip(Ag, TEXT("CrouchIdle"), 1.f, 0.16f);
			ClearUpperClip(Ag, 0.14f);
		}
		return;
	}

	// 2) Reloading (crouched behind cover on post, or tactical walk while moving)
	if (Ag.State == ESoldierState::Reloading || Ag.ReloadTimer > 0.f)
	{
		Ag.TargetAimPitchDeg = 0.f;
		Ag.ReloadTimer -= Dt;
		if (Ag.ReloadTimer <= 0.f)
		{
			Ag.ReloadTimer = 0.f;
			if (Ag.SpareMags > 0)
			{
				--Ag.SpareMags;
				Ag.MagAmmo = Mgr->GetConfig().AKMag;
			}
			ClearUpperClip(Ag, 0.16f);
			if (Ag.State == ESoldierState::Reloading)
			{
				Ag.State = ESoldierState::OnPost;
				Ag.Stance = ETacticalStance::CrouchedCover;
				Ag.CoverDuckTimer = 0.45f;
				PlayBaseClip(Ag, TEXT("CrouchIdle"), 1.f, 0.18f);
			}
		}
		return;
	}

	if (Ag.MagAmmo <= 0)
	{
		if (Ag.SpareMags > 0)
		{
			Ag.ReloadTimer = Mgr->GetConfig().AKReloadS;
			Ag.BurstLeft = 0;
			Ag.TargetAimPitchDeg = 0.f;
			if (!bIsMoving && Ag.State == ESoldierState::OnPost)
			{
				Ag.State = ESoldierState::Reloading;
				Ag.Stance = ETacticalStance::CrouchedCover;
				PlayBaseClip(Ag, TEXT("CrouchIdle"), 1.f, 0.16f);
				PlayUpperClip(Ag, TEXT("Reload"), false, 1.f, 0.98f, 0.08f, 0.18f);
			}
			else
			{
				Ag.Stance = ETacticalStance::HipFireMove;
				PlayUpperClip(Ag, TEXT("Reload"), false, 1.f, 0.95f, 0.08f, 0.18f);
			}
		}
		return;
	}

	FP6MothershipSystem* MS = Mgr->GetMothershipSys();
	FP6FpvSwarmSystem* FpvSys = Mgr->GetFpvSys();
	FP6AirDefenseSystem* AdSys = Mgr->GetAirDefenseSys();
	if (!MS || !FpvSys || !AdSys) return;

	const FVector Eye = U.SpawnLoc + FVector(0.f, 0.f, (Ag.Stance == ETacticalStance::CrouchedCover) ? 105.f : 150.f);
	FVector TargetPt = FVector::ZeroVector;
	FVector TargetVel = FVector::ZeroVector;
	bool bHaveTarget = false;

	// Moving bots engage incoming FPVs <= 240 m (hip-fire); posted bots engage up to FpvSpotCuedAKM (360 m)
	const float MaxFpvRangeM = bIsMoving ? FMath::Min(240.f, Mgr->GetConfig().FpvSpotCuedAKM) : Mgr->GetConfig().FpvSpotCuedAKM;
	float BestFpvD2 = FMath::Square(MaxFpvRangeM * 100.f);
	for (const FActiveFpvDrone& D : FpvSys->GetActiveDrones())
	{
		const float D2 = FVector::DistSquared(Eye, D.Quad.PosCm);
		if (D2 <= BestFpvD2)
		{
			BestFpvD2 = D2;
			TargetPt = D.Quad.PosCm;
			TargetVel = D.Quad.VelMps * 100.f;
			bHaveTarget = true;
		}
	}

	// Posted bots also engage flare-cued Mothership <= VisualLossRangeM
	if (!bIsMoving && !bHaveTarget && MS->IsDeployed() && FVector::Dist(Eye, MS->GetWorldLoc()) <= Mgr->GetConfig().VisualLossRangeM * 100.f)
	{
		if (AdSys->IsFlareConeVisibleFrom(Eye, MS->GetWorldLoc()))
		{
			TargetPt = MS->GetWorldLoc();
			TargetVel = MS->GetVelocityCmS();
			bHaveTarget = true;
		}
	}

	// 3) No airborne target right now -> natural idle cover / scanning / player awareness
	if (!bHaveTarget)
	{
		Ag.TargetAimPitchDeg = 0.f;
		if (bIsMoving)
		{
			if (Ag.Stance == ETacticalStance::HipFireMove && Ag.BurstLeft == 0)
			{
				Ag.Stance = ETacticalStance::Standing;
			}
		}
		else if (Ag.State == ESoldierState::OnPost)
		{
			const bool bAlert = AdSys->HasActiveFlare() || (HotZones.Num() > 0);
			if (bAlert && U.Surface == TEXT("ground") && (Ag.UnitIdx % 2 == 0))
			{
				Ag.Stance = ETacticalStance::CrouchedCover;
				PlayBaseClip(Ag, TEXT("CrouchIdle"), 1.f, 0.22f);
			}
			else
			{
				Ag.Stance = ETacticalStance::Standing;
				PlayBaseClip(Ag, (U.Surface == TEXT("ground")) ? TEXT("GunIdle") : TEXT("ParapetWatch"), 1.f, 0.22f);
			}

			// Look toward nearby player within 12 m, or periodically scan around
			const FVector PlLoc = Mgr->GetPlayerWorldLoc();
			if (U.Surface == TEXT("ground") && FVector::DistSquared(U.SpawnLoc, PlLoc) <= 1200.f * 1200.f)
			{
				const float PlYaw = FMath::RadiansToDegrees(FMath::Atan2(PlLoc.Y - U.SpawnLoc.Y, PlLoc.X - U.SpawnLoc.X));
				Ag.TargetLookYawDeg = FMath::Clamp(FMath::FindDeltaAngleDegrees(Ag.YawDeg, PlYaw), -34.f, 34.f);
			}
			else if (SimTime >= Ag.NextIdleLookTime)
			{
				Ag.NextIdleLookTime = SimTime + FMath::FRandRange(2.5f, 5.5f);
				Ag.TargetLookYawDeg = FMath::FRandRange(-28.f, 28.f);
			}
		}
		return;
	}

	// 4) Have target -> orient & aim pitch upward toward drone/mothership
	const FVector ToTgt = TargetPt - Eye;
	const float DistXY = FMath::Max(1.f, ToTgt.Size2D());
	const float AimYaw = FMath::RadiansToDegrees(FMath::Atan2(ToTgt.Y, ToTgt.X));
	const float AimPitch = FMath::Clamp(FMath::RadiansToDegrees(FMath::Atan2(ToTgt.Z, DistXY)), -18.f, 64.f);

	Ag.TargetYawDeg = AimYaw;
	Ag.TargetLookYawDeg = 0.f;

	if (bIsMoving)
	{
		// Hip-fire tactical step while moving toward incoming FPV
		Ag.Stance = ETacticalStance::HipFireMove;
		Ag.TargetAimPitchDeg = AimPitch;
	}
	else
	{
		// Cover combat cycle: Crouch -> Peek & Aim (GunAim) -> Burst (Shoot) -> Crouch back
		if (Ag.BurstLeft > 0)
		{
			Ag.Stance = ETacticalStance::PeekingAim;
			Ag.TargetAimPitchDeg = AimPitch;
			PlayBaseClip(Ag, TEXT("GunAim"), 1.f, 0.14f);
		}
		else if (Ag.CoverDuckTimer > 0.f)
		{
			Ag.Stance = ETacticalStance::CrouchedCover;
			Ag.TargetAimPitchDeg = 8.f;
			PlayBaseClip(Ag, TEXT("CrouchIdle"), 1.f, 0.18f);
			return;
		}
		else
		{
			Ag.Stance = ETacticalStance::PeekingAim;
			Ag.TargetAimPitchDeg = AimPitch;
			PlayBaseClip(Ag, TEXT("GunAim"), 1.f, 0.15f);
		}
	}

	if (Ag.BurstLeft > 0)
	{
		Ag.ShotCooldown -= Dt;
		if (Ag.ShotCooldown <= 0.f)
		{
			Ag.ShotCooldown = 0.095f;
			--Ag.BurstLeft;
			--Ag.MagAmmo;
			++AKShotsFired;
			const float Dist = ToTgt.Size();
			const float LeadErr = FMath::Max(0.30f, RandG(0.88f, 0.22f));
			const FVector Lead = TargetPt + TargetVel * ((Dist / 71500.f) * LeadErr);
			const float JitterScale = bIsMoving ? 0.046f : ((Ag.Stance == ETacticalStance::PeekingAim) ? 0.028f : 0.034f);
			const float Jitter = Dist * JitterScale;
			const FVector ShootDir = ((Lead + FVector(FMath::FRandRange(-Jitter, Jitter), FMath::FRandRange(-Jitter, Jitter), FMath::FRandRange(-Jitter, Jitter))) - Eye).GetSafeNormal();
			const FVector MuzzleLoc = GetMuzzleWorldLoc(Ag, Eye, ShootDir);

			PlayUpperClip(Ag, TEXT("Shoot"), false, 1.15f, bIsMoving ? 0.88f : 0.94f, 0.04f, 0.14f);
			AdSys->FireSingleTracer(MuzzleLoc, ShootDir, 71500.f, 150000.f, 0.42f, true, Ag.UnitIdx, false);

			if ((Ag.BurstLeft % 3 == 0) && FVector::DistSquared(Eye, Mgr->GetActiveCameraLoc()) <= 16000.f * 16000.f)
			{
				Mgr->SpawnAirSmokePuffPublic(MuzzleLoc + ShootDir * 12.f, ShootDir * 90.f, 0.25f, 0.65f, 0.35f);
			}
			if (SimTime >= Ag.NextSfxTime && (SimTime - LastAKSfxT) >= 0.048f)
			{
				const float CamDist = FVector::Dist(Eye, Mgr->GetActiveCameraLoc());
				if (CamDist <= 95000.f)
				{
					Ag.NextSfxTime = SimTime + 0.088f;
					LastAKSfxT = SimTime;
					const float DelayS = FMath::Clamp(CamDist / 34300.f, 0.f, 1.4f);
					const bool bClose = (CamDist < 5500.f);
					Mgr->ScheduleSound3D(bClose ? TEXT("ak_npc_close") : TEXT("ak_npc_far"), MuzzleLoc, DelayS, bClose ? 0.88f : 0.62f, FMath::FRandRange(0.95f, 1.05f));
				}
			}

			// When burst completes on post, duck back into crouched cover briefly
			if (Ag.BurstLeft == 0 && !bIsMoving)
			{
				Ag.CoverDuckTimer = FMath::FRandRange(0.75f, 1.65f);
				Ag.Stance = ETacticalStance::CrouchedCover;
				PlayBaseClip(Ag, TEXT("CrouchIdle"), 1.f, 0.18f);
			}
		}
	}
	else
	{
		Ag.BurstCooldown -= Dt;
		if (Ag.BurstCooldown <= 0.f && bAllowTraceThisFrame)
		{
			FCollisionQueryParams QP(SCENE_QUERY_STAT(P6SoldierLos), false);
			QP.AddIgnoredActors(Mgr->GetWorldOnlyIgnoreActors());
			FHitResult Hit;
			if (!Mgr->GetWorldSafe()->LineTraceSingleByChannel(Hit, Eye, TargetPt, ECC_Visibility, QP))
			{
				if (!bIsMoving && Ag.AimPrepTimer <= 0.f && Ag.Stance != ETacticalStance::PeekingAim)
				{
					Ag.AimPrepTimer = FMath::FRandRange(0.28f, 0.48f);
					Ag.Stance = ETacticalStance::PeekingAim;
					PlayBaseClip(Ag, TEXT("GunAim"), 1.f, 0.15f);
				}
				if (bIsMoving || Ag.AimPrepTimer <= 0.f)
				{
					Ag.BurstLeft = FMath::RandRange(5, 9);
					Ag.ShotCooldown = 0.f;
					Ag.BurstCooldown = FMath::FRandRange(0.55f, 1.15f);
				}
			}
			else
			{
				Ag.BurstCooldown = 0.55f;
			}
		}
	}
}

void FP6InfantryALifeSystem::Tick(float Dt, float SimTime)
{
	if (!Mgr) return;
	PathBudgetThisFrame = 0;
	FP6ScenarioData& Scen = Mgr->GetScenarioMut();

	for (int32 i = HotZones.Num() - 1; i >= 0; --i)
	{
		if (SimTime >= HotZones[i].ExpiresAt) HotZones.RemoveAt(i);
	}

	// Periodic ground patrol check every 0.75 s for lively S.T.A.L.K.E.R.-like foot patrols
	if (SimTime >= NextPatrolCheckT && Agents.Num() > 0 && Scen.TacticalSlots.Num() > 0)
	{
		NextPatrolCheckT = SimTime + 0.75f;
		const TCHAR* PatrolWalkClips[3] = {TEXT("Walk"), TEXT("PatrolWalk"), TEXT("CrouchWalk")};
		for (int32 Try = 0; Try < Agents.Num(); ++Try)
		{
			FSoldierAgent& Ag = Agents[(PatrolCursor++) % Agents.Num()];
			if (Ag.bPausedInTest || !Scen.Units.IsValidIndex(Ag.UnitIdx) || !Scen.Units[Ag.UnitIdx].bAlive) continue;
			const FP6GarrisonUnit& U = Scen.Units[Ag.UnitIdx];
			if (U.CrewRole != TEXT("rifleman") || U.Surface != TEXT("ground") || Ag.State != ESoldierState::OnPost) continue;
			if (SimTime < Ag.NextPatrolTime) continue;

			Ag.NextPatrolTime = SimTime + FMath::FRandRange(Mgr->GetConfig().PatrolMinS * 0.65f, Mgr->GetConfig().PatrolMaxS * 0.65f);
			int32 SlotIdx = -1;
			if (PickSafeTacticalSlot(Ag, false, SlotIdx))
			{
				const FP6TacticalSlot& S = Scen.TacticalSlots[SlotIdx];
				const FString PClip(PatrolWalkClips[Ag.UnitIdx % 3]);
				const float PSpd = (PClip == TEXT("CrouchWalk")) ? 145.f : FMath::FRandRange(155.f, 185.f);
				if (S.Surface == TEXT("ground") && DispatchAgentToPos(Ag, S.Loc, S.YawDeg, S.Surface, S.BKey, S.EntryLoc, PSpd, 0.f, PClip, false))
				{
					++ALifePatrolMoves;
				}
			}
			break;
		}
	}

	const FVector CamLoc = Mgr->GetActiveCameraLoc();
	const int32 N = Agents.Num();
	for (int32 i = 0; i < N; ++i)
	{
		FSoldierAgent& Ag = Agents[i];
		if (Ag.State == ESoldierState::DeadLinger)
		{
			Ag.DeathLingerLeft -= Dt;
			if (Ag.DeathLingerLeft <= 0.f)
			{
				if (Ag.Actor.IsValid()) Ag.Actor->SetActorHiddenInGame(true);
				Ag.State = ESoldierState::Idle;
			}
			continue;
		}

		if (!Scen.Units.IsValidIndex(Ag.UnitIdx) || !Scen.Units[Ag.UnitIdx].bAlive) continue;
		if (Ag.bPausedInTest) continue;
		FP6GarrisonUnit& Unit = Scen.Units[Ag.UnitIdx];

		// 2-tier LOD: full AimOffset + muzzle bone within 90 m, lightweight URO beyond
		Ag.bFullDetailLod = (FVector::DistSquared(Unit.SpawnLoc, CamLoc) <= 9000.f * 9000.f);

		const bool bAllowLos = ((i + FireCursor) % 4 == 0);
		if (Ag.State == ESoldierState::Idle || Ag.State == ESoldierState::Move || Ag.State == ESoldierState::Relocate)
		{
			TickAgentMovement(Ag, Dt);
			TickAgentAKCombat(Ag, Dt, SimTime, bAllowLos);
		}
		else if (Ag.State == ESoldierState::ClimbStairs || Ag.State == ESoldierState::DescendStairs || Ag.State == ESoldierState::EvadeRoll)
		{
			TickAgentMovement(Ag, Dt);
		}
		else
		{
			TickAgentAKCombat(Ag, Dt, SimTime, bAllowLos);
		}

		// Smooth yaw turn & spine AimOffset interpolation every frame
		const float TurnRate = (Ag.BurstLeft > 0 || Ag.Stance == ETacticalStance::PeekingAim) ? 340.f : 210.f;
		Ag.YawDeg = FRotator::NormalizeAxis(FMath::FixedTurn(Ag.YawDeg, Ag.TargetYawDeg, TurnRate * Dt));
		Unit.YawDeg = Ag.YawDeg;
		Ag.AimPitchDeg = FMath::FInterpTo(Ag.AimPitchDeg, Ag.TargetAimPitchDeg, Dt, 7.5f);
		Ag.LookYawDeg = FMath::FInterpTo(Ag.LookYawDeg, Ag.TargetLookYawDeg, Dt, 4.5f);
		SyncTransform(Ag, Unit.SpawnLoc);

		if (UPripyatSoldierAnimInstance* AnimInst = GetOrInitAnimInst(Ag))
		{
			const bool bWantGrip = !Ag.bAAOperating && (Ag.State == ESoldierState::Move || Ag.State == ESoldierState::Relocate ||
				Ag.State == ESoldierState::ClimbStairs || Ag.State == ESoldierState::DescendStairs || Ag.State == ESoldierState::Idle);
			const float GripW = (Ag.Stance == ETacticalStance::HipFireMove) ? 0.88f : 0.76f;
			AnimInst->SetRifleGripCarry(bWantGrip, GripW);
			AnimInst->SetAimAndLod(Ag.AimPitchDeg, Ag.LookYawDeg, Ag.bFullDetailLod);
		}
	}
	++FireCursor;
}

// ======================= FP6AirDefenseSystem =======================

void FP6AirDefenseSystem::Init(APripyatP6CombatManager* InMgr)
{
	Mgr = InMgr;
	UWorld* W = Mgr ? Mgr->GetWorldSafe() : nullptr;
	if (!W) return;

	static float GTracerMeshLenCm = 160.f;
	static float GTracerMeshThickCm = 2.4f;

	UStaticMesh* TracerSM = LoadObject<UStaticMesh>(nullptr, TEXT("/Game/Pripyat2009/DefenseKit/SM_Def_Tracer.SM_Def_Tracer"));
	UStaticMesh* SphereSM = LoadObject<UStaticMesh>(nullptr, TEXT("/Engine/BasicShapes/Sphere.Sphere"));
	UStaticMesh* CylSM = LoadObject<UStaticMesh>(nullptr, TEXT("/Engine/BasicShapes/Cylinder.Cylinder"));
	UStaticMesh* ConeSM = LoadObject<UStaticMesh>(nullptr, TEXT("/Engine/BasicShapes/Cone.Cone"));
	UStaticMesh* RocketSM = LoadObject<UStaticMesh>(nullptr, TEXT("/Game/Pripyat2009/DefenseKit/SM_Def_SignalRocket.SM_Def_SignalRocket"));
	UStaticMesh* ParachuteSM = LoadObject<UStaticMesh>(nullptr, TEXT("/Game/Pripyat2009/DefenseKit/SM_Def_FlareParachute.SM_Def_FlareParachute"));
	UMaterialInterface* TracerMat = LoadObject<UMaterialInterface>(nullptr, TEXT("/Game/Pripyat2009/DefenseKit/M_Def_Tracer_Warm.M_Def_Tracer_Warm"));
	UMaterialInterface* GlowRedMat = LoadObject<UMaterialInterface>(nullptr, TEXT("/Game/Pripyat2009/DefenseKit/M_Def_Glow_Red.M_Def_Glow_Red"));
	UMaterialInterface* GlowGreenMat = LoadObject<UMaterialInterface>(nullptr, TEXT("/Game/Pripyat2009/DefenseKit/M_Def_Glow_Green.M_Def_Glow_Green"));
	UMaterialInterface* GlowOrangeMat = LoadObject<UMaterialInterface>(nullptr, TEXT("/Game/Pripyat2009/DefenseKit/M_Def_Glow_Orange.M_Def_Glow_Orange"));
	UMaterialInterface* BrightShellMat = LoadObject<UMaterialInterface>(nullptr, TEXT("/Game/Pripyat2009/Materials/M_VFX_BrightShell.M_VFX_BrightShell"));
	UMaterialInterface* HdrAkTracerMat = LoadObject<UMaterialInterface>(nullptr, TEXT("/Game/Pripyat2009/Materials/M_VFX_Tracer_AK_HDR.M_VFX_Tracer_AK_HDR"));
	UMaterialInterface* HdrAaTracerMat = LoadObject<UMaterialInterface>(nullptr, TEXT("/Game/Pripyat2009/Materials/M_VFX_Tracer_AA_HDR.M_VFX_Tracer_AA_HDR"));

	CachedTracerAkMat = HdrAkTracerMat ? HdrAkTracerMat : (GlowGreenMat ? GlowGreenMat : TracerMat);
	CachedTracerAaMat = HdrAaTracerMat ? HdrAaTracerMat : (BrightShellMat ? BrightShellMat : (GlowOrangeMat ? GlowOrangeMat : TracerMat));

	if (TracerSM)
	{
		const FBoxSphereBounds TB = TracerSM->GetBounds();
		GTracerMeshLenCm = FMath::Max(10.f, TB.BoxExtent.X * 2.f);
		GTracerMeshThickCm = FMath::Max(0.5f, TB.BoxExtent.Y * 2.f);
	}

	Mgr->KeepAssetAlive(TracerSM);
	Mgr->KeepAssetAlive(SphereSM);
	Mgr->KeepAssetAlive(CylSM);
	Mgr->KeepAssetAlive(ConeSM);
	Mgr->KeepAssetAlive(RocketSM);
	Mgr->KeepAssetAlive(ParachuteSM);
	Mgr->KeepAssetAlive(TracerMat);
	Mgr->KeepAssetAlive(GlowRedMat);
	Mgr->KeepAssetAlive(GlowGreenMat);
	Mgr->KeepAssetAlive(GlowOrangeMat);
	Mgr->KeepAssetAlive(BrightShellMat);
	Mgr->KeepAssetAlive(HdrAkTracerMat);
	Mgr->KeepAssetAlive(HdrAaTracerMat);

	FActorSpawnParameters Sp;
	Sp.SpawnCollisionHandlingOverride = ESpawnActorCollisionHandlingMethod::AlwaysSpawn;
	const FVector Park(0.f, 0.f, -15900.f);

	PoolTracers.Reset();
	if (TracerSM)
	{
		for (int32 i = 0; i < 168; ++i)
		{
			if (AStaticMeshActor* T = W->SpawnActor<AStaticMeshActor>(Park, FRotator::ZeroRotator, Sp))
			{
				T->SetMobility(EComponentMobility::Movable);
				T->SetActorHiddenInGame(true);
				if (UStaticMeshComponent* SMC = T->GetStaticMeshComponent())
				{
					SMC->SetMobility(EComponentMobility::Movable);
					SMC->SetStaticMesh(TracerSM);
					if (CachedTracerAaMat) SMC->SetMaterial(0, CachedTracerAaMat);
					SMC->SetCastShadow(false);
					SMC->SetCullDistance(240000.f);
					SMC->SetCollisionEnabled(ECollisionEnabled::NoCollision);
				}
				PoolTracers.Add(T);
				Mgr->AddIgnoreActorForPlayerAndWorld(T);
			}
		}

		// Real open-source finned Signal Rocket (SM_Def_SignalRocket) + exhaust cone + burning red flare star
		if (AStaticMeshActor* FA = W->SpawnActor<AStaticMeshActor>(Park, FRotator::ZeroRotator, Sp))
		{
			FA->SetMobility(EComponentMobility::Movable);
			if (UStaticMeshComponent* SMC = FA->GetStaticMeshComponent())
			{
				SMC->SetMobility(EComponentMobility::Movable);
				if (RocketSM)
				{
					SMC->SetStaticMesh(RocketSM);
					SMC->SetWorldScale3D(FVector(2.85f, 2.85f, 2.85f));
				}
				else
				{
					SMC->SetStaticMesh(CylSM ? CylSM : TracerSM);
					if (GlowRedMat) SMC->SetMaterial(0, GlowRedMat);
					SMC->SetWorldScale3D(FVector(1.8f, 1.8f, 4.2f));
				}
				SMC->SetCastShadow(false);
				SMC->SetCullDistance(300000.f);
				SMC->SetCollisionEnabled(ECollisionEnabled::NoCollision);

				if (ConeSM)
				{
					if (UStaticMeshComponent* JetC = NewObject<UStaticMeshComponent>(FA, TEXT("FlareExhaustJet")))
					{
						JetC->RegisterComponent();
						JetC->AttachToComponent(SMC, FAttachmentTransformRules::KeepRelativeTransform);
						JetC->SetMobility(EComponentMobility::Movable);
						JetC->SetStaticMesh(ConeSM);
						if (CachedTracerAaMat) JetC->SetMaterial(0, CachedTracerAaMat);
						JetC->SetRelativeLocation(FVector(-185.f, 0.f, 0.f));
						JetC->SetRelativeRotation(FRotator(90.f, 0.f, 0.f));
						JetC->SetRelativeScale3D(FVector(1.15f, 1.15f, 3.4f));
						JetC->SetCastShadow(false);
						JetC->SetCullDistance(300000.f);
						JetC->SetCollisionEnabled(ECollisionEnabled::NoCollision);
						FlareExhaustComp = JetC;
					}
				}
				if (SphereSM)
				{
					if (UStaticMeshComponent* CoreC = NewObject<UStaticMeshComponent>(FA, TEXT("FlareBurnCore")))
					{
						CoreC->RegisterComponent();
						CoreC->AttachToComponent(SMC, FAttachmentTransformRules::KeepRelativeTransform);
						CoreC->SetMobility(EComponentMobility::Movable);
						CoreC->SetStaticMesh(SphereSM);
						if (GlowRedMat) CoreC->SetMaterial(0, GlowRedMat);
						CoreC->SetRelativeLocation(FVector(135.f, 0.f, 0.f));
						CoreC->SetRelativeScale3D(FVector(1.85f, 1.85f, 1.85f));
						CoreC->SetCastShadow(false);
						CoreC->SetCullDistance(300000.f);
						CoreC->SetCollisionEnabled(ECollisionEnabled::NoCollision);
						FlareBurnCoreComp = CoreC;
					}
				}
			}
			APripyatP6CombatManager::SetPoolActorVisible(FA, false);
			FlareActor = FA;
			Mgr->AddIgnoreActorForPlayerAndWorld(FA);
		}

		// Real open-source Parachute Canopy (SM_Def_FlareParachute) deployed at apex
		if (AStaticMeshActor* PA = W->SpawnActor<AStaticMeshActor>(Park, FRotator::ZeroRotator, Sp))
		{
			PA->SetMobility(EComponentMobility::Movable);
			if (UStaticMeshComponent* SMC = PA->GetStaticMeshComponent())
			{
				SMC->SetMobility(EComponentMobility::Movable);
				if (ParachuteSM)
				{
					SMC->SetStaticMesh(ParachuteSM);
					SMC->SetWorldScale3D(FVector(2.55f, 2.55f, 2.55f));
				}
				else
				{
					SMC->SetStaticMesh(SphereSM ? SphereSM : TracerSM);
					if (GlowOrangeMat) SMC->SetMaterial(0, GlowOrangeMat);
					SMC->SetWorldScale3D(FVector(3.2f, 3.2f, 1.8f));
				}
				SMC->SetCastShadow(false);
				SMC->SetCullDistance(300000.f);
				SMC->SetCollisionEnabled(ECollisionEnabled::NoCollision);
			}
			APripyatP6CombatManager::SetPoolActorVisible(PA, false);
			FlareParachuteActor = PA;
			Mgr->AddIgnoreActorForPlayerAndWorld(PA);
		}
	}

	if (APointLight* FL = W->SpawnActor<APointLight>(Park, FRotator::ZeroRotator, Sp))
	{
		FL->SetActorHiddenInGame(true);
		if (UPointLightComponent* PLC = FL->PointLightComponent)
		{
			PLC->SetMobility(EComponentMobility::Movable);
			PLC->SetLightColor(FLinearColor(1.0f, 0.22f, 0.08f, 1.0f));
			PLC->SetAttenuationRadius(26000.f);
			PLC->SetIntensity(85000.f);
			PLC->SetCastShadows(false);
		}
		FlareLight = FL;
	}

	Reset();
}

void FP6AirDefenseSystem::Reset()
{
	for (const auto& P : PoolTracers)
	{
		if (P.IsValid()) P->SetActorHiddenInGame(true);
	}
	ActiveTracers.Reset();
	bFlareActive = false;
	bFlareRising = false;
	FlareAge = 0.f;
	LastFlareLaunchT = -30.f;
	if (FlareActor.IsValid()) APripyatP6CombatManager::SetPoolActorVisible(FlareActor.Get(), false);
	if (FlareParachuteActor.IsValid()) APripyatP6CombatManager::SetPoolActorVisible(FlareParachuteActor.Get(), false);
	if (FlareLight.IsValid()) FlareLight->SetActorHiddenInGame(true);

	bActiveVisualLock = false;
	SpotCursor = 0;
	InfantrySpotCursor = 0;
	FlareLosCursor = 0;
	FireLosCursor = 0;
	LastTickSimTime = 0.f;
	FlaresLaunched = 0;
	AAShotsFired = 0;
	AAReloadsCompleted = 0;
	AAHitsOnMothership = 0;
	AAHitsOnFpv = 0;
	PickupRelocations = 0;

	Mounts.Reset();
	if (!Mgr) return;
	const FP6ScenarioData& Scen = Mgr->GetScenario();
	const FP6NativeConfig& Cfg = Mgr->GetConfig();

	for (int32 i = 0; i < Scen.Units.Num(); ++i)
	{
		const FP6GarrisonUnit& U = Scen.Units[i];
		if (U.Cls != TEXT("pickup_aa") && U.Cls != TEXT("aa_system") && U.Cls != TEXT("minigun")) continue;
		FAAMountState M;
		M.UnitIdx = i;
		const bool bMinigun = (U.Cls == TEXT("minigun"));
		const bool bPickup = (U.Cls == TEXT("pickup_aa"));
		M.CalTag = bMinigun ? TEXT("AA_MINIGUN") : (bPickup ? TEXT("AA_PICKUP_HMG") : TEXT("AA_ZU23"));
		M.ClipSize = bMinigun ? Cfg.VulcanClip : Cfg.Zu23Clip;
		M.Ammo = M.ClipSize;
		M.ClipsLeft = Cfg.AASpareClips;
		M.AimYaw = U.YawDeg;
		M.AimPitch = 22.f;
		M.BurstCooldown = FMath::FRandRange(0.25f, 1.2f);
		Mounts.Add(M);
	}
}

void FP6AirDefenseSystem::LaunchSignalFlare(const FVector& Origin, const FVector& TowardLoc, float SimTime, const FString& ReasonRu)
{
	FVector Dir2D(TowardLoc.X - Origin.X, TowardLoc.Y - Origin.Y, 0.f);
	if (Dir2D.IsNearlyZero()) Dir2D = FVector(1.f, 0.f, 0.f);
	Dir2D = Dir2D.GetSafeNormal();

	const float D2D = FVector::Dist2D(Origin, TowardLoc);
	const float HorizRun = FMath::Clamp(D2D * 0.42f, 6500.f, 20000.f);
	const float ApexZ = FMath::Max(Origin.Z + 11500.f, FMath::Min(TowardLoc.Z + 3500.f, Origin.Z + 18500.f));
	FlareStart = Origin + FVector(0.f, 0.f, 180.f);
	FlareApex = FVector(Origin.X + Dir2D.X * HorizRun, Origin.Y + Dir2D.Y * HorizRun, ApexZ);
	FlareLoc = FlareStart;
	FlarePrevLoc = FlareStart;
	FlareAge = 0.f;
	FlareSmokeAcc = 0.f;
	bFlareActive = true;
	bFlareRising = true;
	LastFlareLaunchT = SimTime;
	++FlaresLaunched;

	if (FlareParachuteActor.IsValid()) APripyatP6CombatManager::SetPoolActorVisible(FlareParachuteActor.Get(), false);
	if (FlareActor.IsValid())
	{
		APripyatP6CombatManager::SetPoolActorVisible(FlareActor.Get(), true);
		FlareActor->SetActorLocationAndRotation(FlareLoc, (FlareApex - FlareStart).Rotation());
		if (UStaticMeshComponent* SMC = FlareActor->GetStaticMeshComponent())
		{
			SMC->SetWorldScale3D(FVector(2.85f, 2.85f, 2.85f));
		}
		if (FlareExhaustComp.IsValid()) FlareExhaustComp->SetVisibility(true);
		if (FlareBurnCoreComp.IsValid()) FlareBurnCoreComp->SetVisibility(false);
	}
	if (FlareLight.IsValid())
	{
		FlareLight->SetActorHiddenInGame(false);
		FlareLight->SetActorLocation(FlareLoc);
	}

	if (Mgr)
	{
		Mgr->SpawnAirSmokePuffPublic(FlareStart, FVector(0.f, 0.f, 120.f), 2.5f, 5.5f, 2.2f);
		Mgr->PlaySound3DImmediate(TEXT("signal_flare_launch"), FlareStart, 0.95f);
		Mgr->ScheduleSound3D(TEXT("signal_flare_burn"), FlareStart + FVector(0.f, 0.f, 2200.f), 0.45f, 0.72f);
		Mgr->SetStatusBanner(FString::Printf(TEXT("ТРЕВОГА Р6: ЗАПУЩЕНА СИГНАЛЬНАЯ РАКЕТА РСП-30 ПО %s!"), *ReasonRu), 3.0f);
	}
}

bool FP6AirDefenseSystem::LaunchPlayerSignalFlare(const FVector& Origin)
{
	if (!Mgr) return false;
	FP6MothershipSystem* MS = Mgr->GetMothershipSys();
	FP6FpvSwarmSystem* FpvSys = Mgr->GetFpvSys();

	FVector TargetLoc = FVector::ZeroVector;
	FString Reason = TEXT("МАТКЕ PPO");
	bool bHasAirThreat = false;

	if (FpvSys && FpvSys->GetActiveDrones().Num() > 0)
	{
		float BestD2 = 50000.f * 50000.f;
		for (const FActiveFpvDrone& D : FpvSys->GetActiveDrones())
		{
			const float D2 = FVector::DistSquared(Origin, D.Quad.PosCm);
			if (D2 <= BestD2)
			{
				BestD2 = D2;
				TargetLoc = D.Quad.PosCm;
				Reason = TEXT("РОЮ FPV");
				bHasAirThreat = true;
			}
		}
	}
	if (!bHasAirThreat && MS && MS->IsDeployed())
	{
		TargetLoc = MS->GetWorldLoc();
		Reason = TEXT("МАТКЕ PPO");
		bHasAirThreat = true;
	}
	if (!bHasAirThreat)
	{
		Mgr->SetStatusBanner(TEXT("ДРОНЫ НЕ В ВОЗДУХЕ — РАКЕТА РСП-30 НЕ НУЖНА!"), 2.0f);
		return false;
	}
	if ((LastTickSimTime - LastFlareLaunchT) < 6.0f && bFlareActive)
	{
		Mgr->SetStatusBanner(TEXT("ПЕРЕЗАРЯДКА РАКЕТНИЦЫ РСП-30..."), 1.6f);
		return false;
	}
	LaunchSignalFlare(Origin + FVector(0.f, 0.f, 150.f), TargetLoc, LastTickSimTime, Reason);
	Mgr->SetStatusBanner(FString::Printf(TEXT("ВЫ ЗАПУСТИЛИ СИГНАЛЬНУЮ РАКЕТУ РСП-30 ПО %s!"), *Reason), 3.0f);
	return true;
}

void FP6AirDefenseSystem::UpdateSignalFlare(float Dt, float SimTime)
{
	if (!bFlareActive) return;
	FlareAge += Dt;
	const float MaxDur = Mgr ? Mgr->GetConfig().FlareDurationS : 22.f;
	if (FlareAge >= MaxDur)
	{
		bFlareActive = false;
		if (FlareActor.IsValid()) APripyatP6CombatManager::SetPoolActorVisible(FlareActor.Get(), false);
		if (FlareParachuteActor.IsValid()) APripyatP6CombatManager::SetPoolActorVisible(FlareParachuteActor.Get(), false);
		if (FlareLight.IsValid()) FlareLight->SetActorHiddenInGame(true);
		return;
	}

	FlarePrevLoc = FlareLoc;
	const float RiseDur = 2.35f;
	if (FlareAge <= RiseDur)
	{
		const float A = FlareAge / RiseDur;
		const float Arc = 1.f - FMath::Square(1.f - A);
		FlareLoc = FMath::Lerp(FlareStart, FlareApex, Arc);
		bFlareRising = true;
	}
	else
	{
		bFlareRising = false;
		const float FallT = FlareAge - RiseDur;
		FlareLoc = FlareApex + FVector(FallT * 110.f, FallT * 65.f, -FallT * 240.f);
	}

	const float Fade = FMath::Clamp((MaxDur - FlareAge) / 2.5f, 0.25f, 1.f);
	if (bFlareRising)
	{
		// Finned rocket flying nose-first with bright exhaust cone
		const FVector VelDir = FlareLoc - FlarePrevLoc;
		const FRotator RocketRot = VelDir.IsNearlyZero() ? (FlareApex - FlareStart).Rotation() : VelDir.Rotation();
		if (FlareActor.IsValid())
		{
			FlareActor->SetActorLocationAndRotation(FlareLoc, RocketRot);
			if (UStaticMeshComponent* SMC = FlareActor->GetStaticMeshComponent())
			{
				SMC->SetWorldScale3D(FVector(2.85f, 2.85f, 2.85f));
			}
			if (FlareExhaustComp.IsValid())
			{
				FlareExhaustComp->SetVisibility(true);
				FlareExhaustComp->SetRelativeScale3D(FVector(1.15f, 1.15f, 3.0f + 0.8f * FMath::Sin(FlareAge * 38.f)));
			}
			if (FlareBurnCoreComp.IsValid()) FlareBurnCoreComp->SetVisibility(false);
		}
		if (FlareParachuteActor.IsValid()) APripyatP6CombatManager::SetPoolActorVisible(FlareParachuteActor.Get(), false);
	}
	else
	{
		// Parachute deploys overhead while rocket hangs burning crimson flare star
		const float SwayPitch = 5.f * FMath::Sin(FlareAge * 2.1f);
		const float SwayRoll = 5.f * FMath::Cos(FlareAge * 1.7f);
		const float SpinYaw = FlareAge * 26.f;
		if (FlareActor.IsValid())
		{
			FlareActor->SetActorLocationAndRotation(FlareLoc, FRotator(-86.f + SwayPitch, SpinYaw, SwayRoll));
			if (UStaticMeshComponent* SMC = FlareActor->GetStaticMeshComponent())
			{
				SMC->SetWorldScale3D(FVector(2.85f, 2.85f, 2.85f));
			}
			if (FlareExhaustComp.IsValid()) FlareExhaustComp->SetVisibility(false);
			if (FlareBurnCoreComp.IsValid())
			{
				FlareBurnCoreComp->SetVisibility(true);
				const float CorePulse = (1.75f + 0.35f * FMath::Sin(FlareAge * 14.f)) * Fade;
				FlareBurnCoreComp->SetRelativeScale3D(FVector(CorePulse, CorePulse, CorePulse));
			}
		}
		if (FlareParachuteActor.IsValid())
		{
			APripyatP6CombatManager::SetPoolActorVisible(FlareParachuteActor.Get(), true);
			const float Bloom = 2.55f * FMath::Clamp((FlareAge - RiseDur) / 0.45f, 0.25f, 1.0f) * FMath::Clamp(Fade + 0.35f, 0.45f, 1.f);
			FlareParachuteActor->SetActorLocationAndRotation(FlareLoc + FVector(0.f, 0.f, 260.f), FRotator(SwayPitch, SpinYaw, SwayRoll));
			if (UStaticMeshComponent* PSMC = FlareParachuteActor->GetStaticMeshComponent())
			{
				PSMC->SetWorldScale3D(FVector(Bloom, Bloom, Bloom));
			}
		}
	}
	if (FlareLight.IsValid()) FlareLight->SetActorLocation(FlareLoc);

	FlareSmokeAcc += Dt;
	const float SmokeIv = bFlareRising ? 0.09f : 0.22f;
	if (FlareSmokeAcc >= SmokeIv && Mgr)
	{
		FlareSmokeAcc = 0.f;
		if (bFlareRising)
		{
			Mgr->SpawnAirSmokePuffPublic(FlareLoc, FVector(14.f, 10.f, 45.f), 1.6f, 4.2f, 2.0f);
		}
		else
		{
			Mgr->SpawnAirSmokePuffPublic(FlareLoc, FVector(12.f, 8.f, 40.f), 1.8f, 4.6f, 2.2f);
		}
	}
}

bool FP6AirDefenseSystem::IsFlareConeVisibleFrom(const FVector& EyeLoc, const FVector& DroneLoc, float ConeCos) const
{
	if (!bFlareActive) return false;
	const FVector ToFlare = (FlareLoc - EyeLoc).GetSafeNormal();
	const FVector ToDrone = (DroneLoc - EyeLoc).GetSafeNormal();
	return FVector::DotProduct(ToFlare, ToDrone) >= ConeCos;
}

void FP6AirDefenseSystem::SyncMountVisuals(FAAMountState& M, float ExtraPitch, bool bFiringNow)
{
	if (!Mgr) return;
	const FP6ScenarioData& Scen = Mgr->GetScenario();
	if (!Scen.Units.IsValidIndex(M.UnitIdx)) return;
	const FP6GarrisonUnit& U = Scen.Units[M.UnitIdx];
	if (!U.bAlive) return;

	if (U.BodyActor.IsValid())
	{
		U.BodyActor->SetActorLocationAndRotation(U.SpawnLoc, FRotator(0.f, U.YawDeg, 0.f));
	}
	const float Rad = FMath::DegreesToRadians(U.YawDeg);
	const float Cs = FMath::Cos(Rad), Sn = FMath::Sin(Rad);
	const FVector PivWorld(
		U.SpawnLoc.X + U.TurretOffset.X * Cs - U.TurretOffset.Y * Sn,
		U.SpawnLoc.Y + U.TurretOffset.X * Sn + U.TurretOffset.Y * Cs,
		U.SpawnLoc.Z + U.TurretOffset.Z
	);
	const float ClampedPitch = FMath::Clamp(M.AimPitch + ExtraPitch, -10.f, 68.f);
	const float CripRoll = U.bCrippled ? 5.5f : 0.f;
	if (U.TurretActor.IsValid())
	{
		U.TurretActor->SetActorLocationAndRotation(PivWorld, FRotator(ClampedPitch, M.AimYaw, CripRoll));
	}

	// Sync crewman gripping turret spade handles if arrived
	if (FP6InfantryALifeSystem* Inf = Mgr->GetInfantrySys())
	{
		const float AimRad = FMath::DegreesToRadians(M.AimYaw);
		const FVector StandLoc(
			PivWorld.X - FMath::Cos(AimRad) * 80.f,
			PivWorld.Y - FMath::Sin(AimRad) * 80.f,
			U.Cls == TEXT("pickup_aa") ? (U.SpawnLoc.Z + 45.3f) : U.SpawnLoc.Z
		);
		for (int32 s = 0; s < Scen.Units.Num(); ++s)
		{
			if (Scen.Units[s].AssignedMountId == M.UnitIdx && Scen.Units[s].bAlive)
			{
				Inf->SyncGunnerPoseToMount(s, StandLoc, M.AimYaw, M.bReloading, bFiringNow);
				break;
			}
		}
	}
}

void FP6AirDefenseSystem::NotifyExplosionHotZone(const FVector& Loc, float RadiusCm)
{
	if (!Mgr) return;
	FP6ScenarioData& Scen = Mgr->GetScenarioMut();
	if (Scen.PickupRoadSpots.Num() == 0) return;

	const float RelocRCm = Mgr->GetConfig().PickupRelocRadiusM * 100.f;
	for (FAAMountState& M : Mounts)
	{
		if (!Scen.Units.IsValidIndex(M.UnitIdx)) continue;
		const FP6GarrisonUnit& U = Scen.Units[M.UnitIdx];
		if (!U.bAlive || U.Cls != TEXT("pickup_aa") || M.bRelocating) continue;
		if (FP6InfantryALifeSystem* Inf = Mgr->GetInfantrySys())
		{
			if (Inf->IsUnitPausedInTest(M.UnitIdx)) continue;
		}
		if (FVector::Dist(U.SpawnLoc, Loc) > FMath::Max(RadiusCm, RelocRCm)) continue;

		// Pick road spot 26..95 m away
		for (int32 Try = 0; Try < Scen.PickupRoadSpots.Num(); ++Try)
		{
			const FP6RoadSpot& R = Scen.PickupRoadSpots[FMath::RandRange(0, Scen.PickupRoadSpots.Num() - 1)];
			const float D = FVector::Dist2D(U.SpawnLoc, R.Loc);
			if (D >= 2600.f && D <= 9500.f && FVector::Dist2D(R.Loc, Loc) > RelocRCm)
			{
				M.bRelocating = true;
				M.RelocGoal = R.Loc;
				M.RelocGoalYaw = R.YawDeg;
				++PickupRelocations;
				break;
			}
		}
	}
}

void FP6AirDefenseSystem::FireSingleTracer(const FVector& Start, const FVector& Dir, float SpeedCmS, float MaxRangeCm, float ThickScale, bool bIsAK762, int32 ShooterUnitIdx, bool bShooterCrippled)
{
	if (PoolTracers.Num() == 0) return;
	AStaticMeshActor* A = PoolTracers[TracerCursor % PoolTracers.Num()].Get();
	++TracerCursor;
	if (!A) return;
	for (int32 i = ActiveTracers.Num() - 1; i >= 0; --i)
	{
		if (ActiveTracers[i].Actor.Get() == A) ActiveTracers.RemoveAt(i);
	}

	const FVector CamLoc = Mgr ? Mgr->GetActiveCameraLoc() : Start;
	const float CamDist = FVector::Dist(Start, CamLoc);
	const float LenCm = bIsAK762 ? 1150.f : ((ThickScale > 0.65f) ? 2150.f : 1800.f);
	const float ThickCm = bIsAK762
		? FMath::Clamp(8.5f + CamDist * 0.0028f, 8.5f, 125.f)
		: ((ThickScale > 0.65f)
			? FMath::Clamp(15.0f + CamDist * 0.0042f, 15.0f, 185.f)
			: FMath::Clamp(12.0f + CamDist * 0.0035f, 12.0f, 155.f));

	FBallisticTracer Tr;
	Tr.Actor = A;
	Tr.OriginPos = Start;
	Tr.Pos = Start;
	Tr.Vel = Dir.GetSafeNormal() * SpeedCmS;
	Tr.MaxRangeCm = MaxRangeCm;
	Tr.LengthCm = LenCm;
	Tr.ThickScale = ThickScale;
	Tr.ShooterUnitIdx = ShooterUnitIdx;
	Tr.bIsAK762 = bIsAK762;
	Tr.bShooterCrippled = bShooterCrippled;
	Tr.bHitChecked = false;
	APripyatP6CombatManager::SetPoolActorVisible(A, true);
	if (UStaticMeshComponent* SMC = A->GetStaticMeshComponent())
	{
		UMaterialInterface* WantTMat = bIsAK762 ? (CachedTracerAkMat ? CachedTracerAkMat : CachedTracerAaMat)
		                                        : (CachedTracerAaMat ? CachedTracerAaMat : CachedTracerAkMat);
		if (WantTMat) SMC->SetMaterial(0, WantTMat);
		float MeshBaseL = 160.f, MeshBaseT = 2.4f;
		if (UStaticMesh* TM = SMC->GetStaticMesh())
		{
			const FBoxSphereBounds TB = TM->GetBounds();
			MeshBaseL = FMath::Max(10.f, TB.BoxExtent.X * 2.f);
			MeshBaseT = FMath::Max(0.5f, TB.BoxExtent.Y * 2.f);
		}
		SMC->SetWorldScale3D(FVector(LenCm / MeshBaseL, ThickCm / MeshBaseT, ThickCm / MeshBaseT));
	}
	A->SetActorLocationAndRotation(Start, Dir.Rotation());
	ActiveTracers.Add(Tr);
}

void FP6AirDefenseSystem::TickTracers(float Dt, float SimTime)
{
	FP6MothershipSystem* MS = Mgr ? Mgr->GetMothershipSys() : nullptr;
	FP6FpvSwarmSystem* FpvSys = Mgr ? Mgr->GetFpvSys() : nullptr;
	UWorld* W = Mgr ? Mgr->GetWorldSafe() : nullptr;
	const FVector Listener = Mgr ? Mgr->GetPlayerWorldLoc() : FVector::ZeroVector;
	const FVector CamLoc = Mgr ? Mgr->GetActiveCameraLoc() : Listener;

	for (int32 i = ActiveTracers.Num() - 1; i >= 0; --i)
	{
		FBallisticTracer& Tr = ActiveTracers[i];
		const FVector Prev = Tr.Pos;
		const FVector Step = Tr.Vel * Dt;
		Tr.Pos += Step;
		Tr.TraveledCm += Step.Size();

		auto IsTracerOccluded = [&](const FVector& TargetPt) -> bool
		{
			if (!W || !Mgr) return false;
			FCollisionQueryParams WallQP(SCENE_QUERY_STAT(P6TracerWall), false);
			WallQP.AddIgnoredActors(Mgr->GetWorldOnlyIgnoreActors());
			FHitResult WallHit;
			return W->LineTraceSingleByChannel(WallHit, Tr.OriginPos, TargetPt, ECC_Visibility, WallQP);
		};

		bool bHit = false;
		if (MS && MS->IsDeployed())
		{
			const FVector Cl = FMath::ClosestPointOnSegment(MS->GetWorldLoc(), Prev, Tr.Pos);
			if (FVector::DistSquared(Cl, MS->GetWorldLoc()) <= 145.f * 145.f)
			{
				bHit = true;
				if (!IsTracerOccluded(Cl))
				{
					++AAHitsOnMothership;
					MS->ApplyDamage(8.5f, false, TEXT("ПВО Р6"), (Tr.ThickScale > 0.35f) ? TEXT("ЗУ-23") : TEXT("ВУЛКАН"));
				}
			}
		}
		if (!bHit && !Tr.bHitChecked && FpvSys)
		{
			const auto& Drones = FpvSys->GetActiveDrones();
			for (int32 d = 0; d < Drones.Num(); ++d)
			{
				const FVector DLoc = Drones[d].Quad.PosCm;
				const FVector Cl = FMath::ClosestPointOnSegment(DLoc, Prev, Tr.Pos);
				const float DistSeg = FVector::Dist(Cl, DLoc);
				if (DistSeg <= 135.f)
				{
					Tr.bHitChecked = true;
					if (IsTracerOccluded(Cl))
					{
						bHit = true;
						break;
					}
					// Realistic ~20-30% FPV shootdown tuned across AA + AK-47 fire
					const float SpdMps = Drones[d].Quad.SpeedMps();
					const float EvM = (SpdMps > 24.f) ? 0.68f : 0.92f;
					const float CripM = Tr.bShooterCrippled ? 0.32f : 1.0f;
					const float ProxM = FMath::Max(0.38f, 1.0f - 0.50f * (DistSeg / 135.f));
					const float BaseP = Tr.bIsAK762 ? 0.115f : 0.28f;
					const float HunterEvasionM = 1.0f;
					const float PHit = FMath::Clamp(BaseP * EvM * CripM * ProxM * HunterEvasionM, 0.02f, Tr.bIsAK762 ? 0.135f : 0.30f);
					if (FMath::FRand() <= PHit)
					{
						bHit = true;
						++AAHitsOnFpv;
						const float AkDmgCfg = Mgr ? FMath::Max(5.f, Mgr->GetConfig().AKFpvDamage) : 26.f;
						const float AaDmgCfg = Mgr ? FMath::Max(5.f, Mgr->GetConfig().AAFpvDamage) : 28.f;
						const float Dmg = Tr.bIsAK762 ? AkDmgCfg : AaDmgCfg;
						const FString WTag = Tr.bIsAK762 ? TEXT("АК-47") : ((Tr.ThickScale > 0.65f) ? TEXT("23мм") : TEXT("7.62/20мм"));
						FpvSys->ApplyDamageToDrone(d, Dmg, false, Tr.bIsAK762 ? TEXT("Стрелок Р6") : TEXT("ПВО Р6"), WTag);
					}
					break;
				}
			}
		}

		if (!Tr.bWhizPlayed && Mgr && FVector::DistSquared(Tr.Pos, Listener) <= 1800.f * 1800.f && (SimTime - LastWhizSfxT) >= 0.45f)
		{
			Tr.bWhizPlayed = true;
			LastWhizSfxT = SimTime;
			Mgr->PlaySound3DImmediate(TEXT("aa_tracer_whiz"), Tr.Pos, 0.70f);
		}

		if (bHit || Tr.TraveledCm >= Tr.MaxRangeCm || !Tr.Actor.IsValid())
		{
			if (Tr.Actor.IsValid()) APripyatP6CombatManager::SetPoolActorVisible(Tr.Actor.Get(), false);
			ActiveTracers.RemoveAt(i);
			continue;
		}

		if (UStaticMeshComponent* SMC = Tr.Actor->GetStaticMeshComponent())
		{
			const float CamDist = FVector::Dist(Tr.Pos, CamLoc);
			const float ThickCm = Tr.bIsAK762
				? FMath::Clamp(8.5f + CamDist * 0.0028f, 8.5f, 125.f)
				: ((Tr.ThickScale > 0.65f)
					? FMath::Clamp(15.0f + CamDist * 0.0042f, 15.0f, 185.f)
					: FMath::Clamp(12.0f + CamDist * 0.0035f, 12.0f, 155.f));
			float MeshBaseL = 160.f, MeshBaseT = 2.4f;
			if (UStaticMesh* TM = SMC->GetStaticMesh())
			{
				const FBoxSphereBounds TB = TM->GetBounds();
				MeshBaseL = FMath::Max(10.f, TB.BoxExtent.X * 2.f);
				MeshBaseT = FMath::Max(0.5f, TB.BoxExtent.Y * 2.f);
			}
			SMC->SetWorldScale3D(FVector(Tr.LengthCm / MeshBaseL, ThickCm / MeshBaseT, ThickCm / MeshBaseT));
		}
		Tr.Actor->SetActorLocationAndRotation(Tr.Pos, Tr.Vel.Rotation());
	}
}

void FP6AirDefenseSystem::Tick(float Dt, float SimTime)
{
	if (!Mgr) return;
	LastTickSimTime = SimTime;
	UWorld* W = Mgr->GetWorldSafe();
	if (!W) return;

	UpdateSignalFlare(Dt, SimTime);

	FP6ScenarioData& Scen = Mgr->GetScenarioMut();
	const FP6NativeConfig& Cfg = Mgr->GetConfig();
	FP6MothershipSystem* MS = Mgr->GetMothershipSys();
	FP6FpvSwarmSystem* FpvSys = Mgr->GetFpvSys();
	FP6InfantryALifeSystem* Inf = Mgr->GetInfantrySys();

	FCollisionQueryParams QP(SCENE_QUERY_STAT(P6AADetect), false);
	QP.AddIgnoredActors(Mgr->GetWorldOnlyIgnoreActors());

	// 1) Naked-eye <= 680 m spotter check -> trigger РСП-30 flare chain!
	bActiveVisualLock = false;
	if (MS && MS->IsDeployed() && Mounts.Num() > 0)
	{
		const float FirstSpotCm = Cfg.FirstSpotRangeM * 100.f;
		const float LossRangeCm = Cfg.VisualLossRangeM * 100.f;
		const FVector MLoc = MS->GetWorldLoc();

		for (int32 Checked = 0, Traces = 0; Checked < Mounts.Num() && Traces < 2; ++Checked)
		{
			FAAMountState& M = Mounts[(SpotCursor++) % Mounts.Num()];
			if (!Scen.Units.IsValidIndex(M.UnitIdx) || !Scen.Units[M.UnitIdx].bAlive) continue;
			const FP6GarrisonUnit& U = Scen.Units[M.UnitIdx];
			if (Inf && !Inf->IsMountManned(M.UnitIdx, SimTime)) continue;
			if (SimTime < U.SuppressedUntil) continue;
			const FVector Eye = U.SpawnLoc + FVector(0.f, 0.f, 165.f);
			const float D = FVector::Dist(Eye, MLoc);
			if (D <= FirstSpotCm)
			{
				++Traces;
				FHitResult Hit;
				if (!W->LineTraceSingleByChannel(Hit, Eye, MLoc, ECC_Visibility, QP))
				{
					bActiveVisualLock = true;
					if (!bFlareActive && (SimTime - LastFlareLaunchT) >= Cfg.FlareCooldownS)
					{
						LaunchSignalFlare(Eye, MLoc, SimTime);
					}
					break;
				}
			}
		}
		if (!bActiveVisualLock && Inf)
		{
			const TArray<FSoldierAgent>& InfAgents = Inf->GetAgents();
			for (int32 Checked = 0, Traces = 0; Checked < InfAgents.Num() && Traces < 2; ++Checked)
			{
				const FSoldierAgent& Ag = InfAgents[(InfantrySpotCursor++) % InfAgents.Num()];
				if (Ag.bPausedInTest || !Scen.Units.IsValidIndex(Ag.UnitIdx) || !Scen.Units[Ag.UnitIdx].bAlive || Ag.State != ESoldierState::OnPost) continue;
				const FP6GarrisonUnit& IU = Scen.Units[Ag.UnitIdx];
				if (SimTime < IU.SuppressedUntil) continue;
				const FVector Eye = IU.SpawnLoc + FVector(0.f, 0.f, 160.f);
				if (FVector::Dist(Eye, MLoc) <= FirstSpotCm)
				{
					++Traces;
					FHitResult Hit;
					if (!W->LineTraceSingleByChannel(Hit, Eye, MLoc, ECC_Visibility, QP))
					{
						bActiveVisualLock = true;
						if (!bFlareActive && (SimTime - LastFlareLaunchT) >= Cfg.FlareCooldownS)
						{
							LaunchSignalFlare(Eye, MLoc, SimTime);
						}
						break;
					}
				}
			}
		}
		if (bFlareActive && MS->GetMinBotDistM() <= Cfg.VisualLossRangeM)
		{
			bActiveVisualLock = true;
		}
		if (MS->GetMinBotDistM() > Cfg.VisualLossRangeM)
		{
			bActiveVisualLock = false;
		}
	}

	// 1b) Bot signal rocket trigger upon spotting incoming FPV swarm (<= 420 m)
	if (!bFlareActive && (SimTime - LastFlareLaunchT) >= Cfg.FlareCooldownS && FpvSys && FpvSys->GetActiveDrones().Num() > 0)
	{
		const float FpvFlareSpotSq = 42000.f * 42000.f;
		bool bFiredFpvFlare = false;
		for (int32 Checked = 0, Traces = 0; Checked < Mounts.Num() && Traces < 2 && !bFiredFpvFlare; ++Checked)
		{
			FAAMountState& M = Mounts[(SpotCursor++) % Mounts.Num()];
			if (!Scen.Units.IsValidIndex(M.UnitIdx) || !Scen.Units[M.UnitIdx].bAlive) continue;
			const FP6GarrisonUnit& U = Scen.Units[M.UnitIdx];
			if (Inf && !Inf->IsMountManned(M.UnitIdx, SimTime)) continue;
			if (SimTime < U.SuppressedUntil) continue;
			const FVector Eye = U.SpawnLoc + FVector(0.f, 0.f, 165.f);
			for (const FActiveFpvDrone& D : FpvSys->GetActiveDrones())
			{
				if (FVector::DistSquared(Eye, D.Quad.PosCm) <= FpvFlareSpotSq)
				{
					++Traces;
					FHitResult Hit;
					if (!W->LineTraceSingleByChannel(Hit, Eye, D.Quad.PosCm, ECC_Visibility, QP))
					{
						LaunchSignalFlare(Eye, D.Quad.PosCm, SimTime, TEXT("РОЮ FPV"));
						bFiredFpvFlare = true;
					}
					break;
				}
			}
		}
		if (!bFiredFpvFlare && Inf)
		{
			const TArray<FSoldierAgent>& InfAgents = Inf->GetAgents();
			for (int32 Checked = 0, Traces = 0; Checked < InfAgents.Num() && Traces < 2 && !bFiredFpvFlare; ++Checked)
			{
				const FSoldierAgent& Ag = InfAgents[(InfantrySpotCursor++) % InfAgents.Num()];
				if (Ag.bPausedInTest || !Scen.Units.IsValidIndex(Ag.UnitIdx) || !Scen.Units[Ag.UnitIdx].bAlive || Ag.State != ESoldierState::OnPost) continue;
				const FP6GarrisonUnit& IU = Scen.Units[Ag.UnitIdx];
				if (SimTime < IU.SuppressedUntil) continue;
				const FVector Eye = IU.SpawnLoc + FVector(0.f, 0.f, 160.f);
				for (const FActiveFpvDrone& D : FpvSys->GetActiveDrones())
				{
					if (FVector::DistSquared(Eye, D.Quad.PosCm) <= FpvFlareSpotSq)
					{
						++Traces;
						FHitResult Hit;
						if (!W->LineTraceSingleByChannel(Hit, Eye, D.Quad.PosCm, ECC_Visibility, QP))
						{
							LaunchSignalFlare(Eye, D.Quad.PosCm, SimTime, TEXT("РОЮ FPV"));
							bFiredFpvFlare = true;
						}
						break;
					}
				}
			}
		}
	}

	// 2) Step each mount: pickup road relocation, flare cone LOS, reload, burst firing
	const float FpvUncuedCm = Cfg.FpvSpotUncuedM * 100.f;
	const float FpvCuedCm = Cfg.FpvSpotCuedAAM * 100.f;
	const float VisualLossCm = Cfg.VisualLossRangeM * 100.f;

	for (int32 mIdx = 0; mIdx < Mounts.Num(); ++mIdx)
	{
		FAAMountState& M = Mounts[mIdx];
		if (!Scen.Units.IsValidIndex(M.UnitIdx) || !Scen.Units[M.UnitIdx].bAlive) continue;
		FP6GarrisonUnit& U = Scen.Units[M.UnitIdx];

		if (M.bRelocating)
		{
			FVector Diff = M.RelocGoal - U.SpawnLoc;
			const float Step = 760.f * Dt;
			if (Diff.Size2D() <= Step + 40.f)
			{
				U.SpawnLoc = M.RelocGoal;
				U.BaseLoc = M.RelocGoal;
				U.YawDeg = M.RelocGoalYaw;
				M.bRelocating = false;
			}
			else
			{
				const FVector Dir = FVector(Diff.X, Diff.Y, 0.f).GetSafeNormal();
				U.SpawnLoc += Dir * Step;
				U.SpawnLoc.Z = Mgr->FastGroundZ(U.SpawnLoc.X, U.SpawnLoc.Y);
				U.YawDeg = FMath::RadiansToDegrees(FMath::Atan2(Dir.Y, Dir.X));
			}
			SyncMountVisuals(M, 0.f, false);
			continue;
		}

		const bool bManned = (!Inf) || Inf->IsMountManned(M.UnitIdx, SimTime);
		if (!bManned || M.bOutOfAmmo || SimTime < U.SuppressedUntil)
		{
			M.BurstLeft = 0;
			SyncMountVisuals(M, 0.f, false);
			continue;
		}

		if (M.bReloading)
		{
			M.ReloadTimer -= Dt;
			if (M.ReloadTimer <= 0.f)
			{
				M.bReloading = false;
				if (M.ClipsLeft > 0)
				{
					--M.ClipsLeft;
					M.Ammo = M.ClipSize;
					++AAReloadsCompleted;
				}
			}
			SyncMountVisuals(M, 0.f, false);
			continue;
		}

		if (M.Ammo <= 0)
		{
			if (M.ClipsLeft > 0)
			{
				M.bReloading = true;
				M.ReloadTimer = Cfg.AAReloadS;
				M.BurstLeft = 0;
				if (FVector::Dist(U.SpawnLoc, Mgr->GetPlayerWorldLoc()) <= 12000.f)
				{
					Mgr->PlaySound3DImmediate(TEXT("aa_reload_clank"), U.SpawnLoc, 0.75f);
				}
			}
			else
			{
				M.bOutOfAmmo = true;
				if (Inf)
				{
					for (int32 s = 0; s < Scen.Units.Num(); ++s)
					{
						if (Scen.Units[s].AssignedMountId == M.UnitIdx) Inf->SetGunnerMode(s, false, false);
					}
				}
			}
			SyncMountVisuals(M, 0.f, false);
			continue;
		}

		// Target selection: incoming FPV within 320m (or 460m when flare active), else Mothership <= 770m on flare cone
		const FVector Eye = U.SpawnLoc + FVector(0.f, 0.f, 165.f);
		FVector TgtPos = FVector::ZeroVector, TgtVel = FVector::ZeroVector;
		bool bHaveTgt = false;

		if (FpvSys && FpvSys->GetActiveDrones().Num() > 0)
		{
			const float MaxFpvCm = bFlareActive ? FpvCuedCm : FpvUncuedCm;
			float BestD2 = MaxFpvCm * MaxFpvCm;
			for (const FActiveFpvDrone& D : FpvSys->GetActiveDrones())
			{
				const float D2 = FVector::DistSquared(Eye, D.Quad.PosCm);
				if (D2 <= BestD2)
				{
					BestD2 = D2;
					TgtPos = D.Quad.PosCm;
					TgtVel = D.Quad.VelMps * 100.f;
					bHaveTgt = true;
				}
			}
		}

		if (!bHaveTgt && MS && MS->IsDeployed() && FVector::Dist(Eye, MS->GetWorldLoc()) <= VisualLossCm)
		{
			if ((mIdx + FlareLosCursor) % 8 == 0)
			{
				M.bHasFlareConeLOS = IsFlareConeVisibleFrom(Eye, MS->GetWorldLoc());
			}
			if (M.bHasFlareConeLOS)
			{
				TgtPos = MS->GetWorldLoc();
				TgtVel = MS->GetVelocityCmS();
				bHaveTgt = true;
			}
		}

		if (!bHaveTgt)
		{
			SyncMountVisuals(M, 0.f, false);
			continue;
		}

		// Slew turret smoothly toward lead point
		const bool bMinigun = (M.CalTag == TEXT("AA_MINIGUN"));
		const bool bPickupHMG = (M.CalTag == TEXT("AA_PICKUP_HMG"));
		const float BulSpd = bMinigun ? 85000.f : 97000.f;
		const float Dist = FVector::Dist(Eye, TgtPos);
		const FVector LeadPt = TgtPos + TgtVel * (Dist / BulSpd);
		const FVector ToLead = (LeadPt - Eye).GetSafeNormal();
		const FRotator DesR = ToLead.Rotation();
		const float ClampedDesPitch = FMath::Clamp(DesR.Pitch, -8.f, 68.f);
		M.AimYaw = FRotator::NormalizeAxis(M.AimYaw + FMath::FindDeltaAngleDegrees(M.AimYaw, DesR.Yaw) * FMath::Min(1.f, Dt * 9.f));
		M.AimPitch = FMath::FInterpTo(M.AimPitch, ClampedDesPitch, Dt, 9.f);
		const bool bAligned = (FMath::Abs(FMath::FindDeltaAngleDegrees(M.AimYaw, DesR.Yaw)) <= 18.f) && (FMath::Abs(M.AimPitch - ClampedDesPitch) <= 18.f);

		bool bFiredNow = false;
		if (M.BurstLeft > 0)
		{
			if (bAligned)
			{
				M.ShotCooldown -= Dt;
				if (M.ShotCooldown <= 0.f)
				{
					M.ShotCooldown = bMinigun ? 0.046f : (bPickupHMG ? 0.128f : 0.155f);
					--M.BurstLeft;
					--M.Ammo;
					++AAShotsFired;
					bFiredNow = true;
					M.RecoilT = 0.08f;

					const float LeadErr = FMath::Max(0.30f, RandG(0.88f, 0.22f));
					const FVector ImperfectLead = TgtPos + TgtVel * ((Dist / BulSpd) * LeadErr);
					const float SpreadRad = bMinigun ? (U.bCrippled ? 0.048f : 0.024f) : (U.bCrippled ? 0.044f : 0.020f);
					const float Jitter = Dist * SpreadRad;
					const FVector ShootDir = ((ImperfectLead + FVector(FMath::FRandRange(-Jitter, Jitter), FMath::FRandRange(-Jitter, Jitter), FMath::FRandRange(-Jitter, Jitter))) - Eye).GetSafeNormal();
					FireSingleTracer(Eye + ShootDir * 110.f, ShootDir, BulSpd, 350000.f, bMinigun ? 0.58f : (bPickupHMG ? 0.66f : 0.74f), false, M.UnitIdx, U.bCrippled);

					if (bMinigun && SimTime >= M.NextSfxTime)
					{
						M.NextSfxTime = SimTime + 0.90f;
						LastAASfxT = SimTime;
						const float CamDist = FVector::Dist(Eye, Mgr->GetActiveCameraLoc());
						if (CamDist <= 125000.f)
						{
							const float DelayS = FMath::Clamp(CamDist / 34300.f, 0.f, 1.5f);
							const bool bClose = (CamDist < 8500.f);
							Mgr->ScheduleSound3D(bClose ? TEXT("aa_vulcan_close") : TEXT("aa_vulcan_far"), Eye, DelayS, bClose ? 1.00f : 0.78f, FMath::FRandRange(0.97f, 1.04f));
						}
					}
					else if (!bMinigun && SimTime >= M.NextSfxTime && (SimTime - LastAASfxT) >= 0.035f)
					{
						M.NextSfxTime = SimTime + (bPickupHMG ? 0.122f : 0.148f);
						LastAASfxT = SimTime;
						const float CamDist = FVector::Dist(Eye, Mgr->GetActiveCameraLoc());
						if (CamDist <= 135000.f)
						{
							const float DelayS = FMath::Clamp(CamDist / 34300.f, 0.f, 1.5f);
							const float CloseThresh = bPickupHMG ? 7500.f : 8500.f;
							const bool bClose = (CamDist < CloseThresh);
							const FString Key = bPickupHMG
								? (bClose ? TEXT("aa_pickup_close") : TEXT("aa_pickup_far"))
								: (bClose ? TEXT("aa_zu23_close") : TEXT("aa_zu23_far"));
							Mgr->ScheduleSound3D(Key, Eye, DelayS, bClose ? 0.98f : 0.76f, FMath::FRandRange(0.96f, 1.04f));
						}
					}
				}
			}
		}
		else
		{
			M.BurstCooldown -= Dt;
			if (bAligned && M.BurstCooldown <= 0.f && ((mIdx + FireLosCursor) % 3 == 0))
			{
				FHitResult Hit;
				if (!W->LineTraceSingleByChannel(Hit, Eye, TgtPos, ECC_Visibility, QP))
				{
					M.BurstLeft = bMinigun ? FMath::RandRange(14, 20) : (bPickupHMG ? FMath::RandRange(4, 7) : FMath::RandRange(4, 6));
					M.ShotCooldown = 0.f;
					M.BurstCooldown = FMath::FRandRange(0.70f, 1.30f);
					if (bMinigun && SimTime >= M.NextSfxTime)
					{
						M.NextSfxTime = SimTime + 0.90f;
						LastAASfxT = SimTime;
						const float CamDist = FVector::Dist(Eye, Mgr->GetActiveCameraLoc());
						if (CamDist <= 125000.f)
						{
							const float DelayS = FMath::Clamp(CamDist / 34300.f, 0.f, 1.5f);
							const bool bClose = (CamDist < 8500.f);
							Mgr->ScheduleSound3D(bClose ? TEXT("aa_vulcan_close") : TEXT("aa_vulcan_far"), Eye, DelayS, bClose ? 1.00f : 0.78f, FMath::FRandRange(0.97f, 1.04f));
						}
					}
				}
				else
				{
					M.BurstCooldown = 0.50f;
				}
			}
		}

		M.RecoilT = FMath::Max(0.f, M.RecoilT - Dt);
		SyncMountVisuals(M, (M.RecoilT > 0.f) ? -1.8f : 0.f, bFiredNow);
	}

	++FlareLosCursor;
	++FireLosCursor;
	TickTracers(Dt, SimTime);
}

#include "PripyatSoldierAnimInstance.h"

#include "Animation/AnimationPoseData.h"
#include "Animation/AnimNodeBase.h"
#include "Animation/AnimSequence.h"
#include "AnimationRuntime.h"
#include "BoneContainer.h"
#include "BonePose.h"

namespace
{
	static float AdvanceAnimClock(UAnimSequence* Seq, float CurTime, float DeltaSeconds, float PlayRate, bool bLoop, bool& bOutFinishedOneShot)
	{
		bOutFinishedOneShot = false;
		if (!Seq || !IsValid(Seq))
		{
			return 0.f;
		}
		const float Len = Seq->GetPlayLength();
		if (Len <= KINDA_SMALL_NUMBER)
		{
			bOutFinishedOneShot = !bLoop;
			return 0.f;
		}
		float NextT = CurTime + DeltaSeconds * PlayRate;
		if (bLoop)
		{
			NextT = FMath::Fmod(NextT, Len);
			if (NextT < 0.f)
			{
				NextT += Len;
			}
		}
		else
		{
			if (NextT >= Len)
			{
				NextT = Len;
				bOutFinishedOneShot = true;
			}
			else if (NextT < 0.f)
			{
				NextT = 0.f;
			}
		}
		return NextT;
	}

	static FCompactPoseBoneIndex FindCompactBoneSafe(const FBoneContainer& InRequiredBones, const FName& BoneName)
	{
		const int32 SkelIdx = InRequiredBones.GetPoseBoneIndexForBoneName(BoneName);
		if (SkelIdx != INDEX_NONE)
		{
			return InRequiredBones.MakeCompactPoseIndex(FMeshPoseBoneIndex(SkelIdx));
		}
		return FCompactPoseBoneIndex(INDEX_NONE);
	}

	static void ApplyCSRotationToLocalBone(FCompactPose& Pose, const FBoneContainer& BoneCont, FCompactPoseBoneIndex TargetBoneIdx, const FQuat& DeltaCS)
	{
		if (TargetBoneIdx.GetInt() == INDEX_NONE || TargetBoneIdx.GetInt() >= Pose.GetNumBones())
		{
			return;
		}
		FQuat ParentCS = FQuat::Identity;
		FCompactPoseBoneIndex CurIdx = BoneCont.GetParentBoneIndex(TargetBoneIdx);
		int32 Guard = 0;
		while (CurIdx.GetInt() != INDEX_NONE && CurIdx.GetInt() < Pose.GetNumBones() && Guard < 64)
		{
			ParentCS = Pose[CurIdx].GetRotation() * ParentCS;
			CurIdx = BoneCont.GetParentBoneIndex(CurIdx);
			++Guard;
		}
		ParentCS.Normalize();
		const FQuat OrigLocal = Pose[TargetBoneIdx].GetRotation();
		const FQuat BoneCS = (ParentCS * OrigLocal).GetNormalized();
		const FQuat RotatedCS = (DeltaCS * BoneCS).GetNormalized();
		const FQuat NewLocal = (ParentCS.Inverse() * RotatedCS).GetNormalized();
		Pose[TargetBoneIdx].SetRotation(NewLocal);
	}
}

void FPripyatSoldierAnimProxy::Initialize(UAnimInstance* InAnimInstance)
{
	FAnimInstanceProxy::Initialize(InAnimInstance);
	CachedNumBones = 0;
	UpperBodyWeights.Reset();
	ArmsOnlyWeights.Reset();
	WorkingWeights.Reset();
	RebuildBoneCache(GetRequiredBones());

	if (const UPripyatSoldierAnimInstance* Inst = Cast<UPripyatSoldierAnimInstance>(InAnimInstance))
	{
		UAnimSequence* SafeFb = (Inst->FallbackIdleSeq && IsValid(Inst->FallbackIdleSeq)) ? Inst->FallbackIdleSeq : nullptr;
		UAnimSequence* SafeBase = (Inst->BaseSeq && IsValid(Inst->BaseSeq)) ? Inst->BaseSeq : SafeFb;
		EvalBaseSeq = SafeBase;
		EvalCarryGripSeq = (Inst->CarryGripSeq && IsValid(Inst->CarryGripSeq)) ? Inst->CarryGripSeq : SafeBase;
		EvalBaseTime = Inst->BaseTime;
		EvalBaseBlendAlpha = 1.f;
		EvalRifleGripWeight = Inst->bHoldRifleGrip ? Inst->RifleGripWeight : 0.f;
	}
}

void FPripyatSoldierAnimProxy::RebuildBoneCache(const FBoneContainer& InRequiredBones)
{
	if (!InRequiredBones.IsValid())
	{
		return;
	}
	const int32 NumBones = InRequiredBones.GetCompactPoseNumBones();
	if (NumBones <= 0)
	{
		return;
	}
	CachedNumBones = NumBones;

	Spine01Idx = FindCompactBoneSafe(InRequiredBones, TEXT("spine_01"));
	Spine02Idx = FindCompactBoneSafe(InRequiredBones, TEXT("spine_02"));
	Spine03Idx = FindCompactBoneSafe(InRequiredBones, TEXT("spine_03"));
	NeckIdx = FindCompactBoneSafe(InRequiredBones, TEXT("neck_01"));
	HeadIdx = FindCompactBoneSafe(InRequiredBones, TEXT("Head"));

	const FCompactPoseBoneIndex ClavL = FindCompactBoneSafe(InRequiredBones, TEXT("clavicle_l"));
	const FCompactPoseBoneIndex ClavR = FindCompactBoneSafe(InRequiredBones, TEXT("clavicle_r"));

	UpperBodyWeights.SetNumZeroed(NumBones);
	ArmsOnlyWeights.SetNumZeroed(NumBones);
	WorkingWeights.SetNumZeroed(NumBones);

	for (int32 BoneInt = 0; BoneInt < NumBones; ++BoneInt)
	{
		const FCompactPoseBoneIndex BoneIdx(BoneInt);
		if (BoneIdx == Spine01Idx)
		{
			UpperBodyWeights[BoneInt] = 0.35f;
			continue;
		}
		if (BoneIdx == Spine02Idx)
		{
			UpperBodyWeights[BoneInt] = 0.72f;
			continue;
		}
		if (BoneIdx == Spine03Idx)
		{
			UpperBodyWeights[BoneInt] = 1.0f;
			ArmsOnlyWeights[BoneInt] = 0.35f;
			continue;
		}
		if (BoneIdx == ClavL || BoneIdx == ClavR)
		{
			UpperBodyWeights[BoneInt] = 1.0f;
			ArmsOnlyWeights[BoneInt] = 1.0f;
			continue;
		}
		if (BoneIdx == NeckIdx || BoneIdx == HeadIdx)
		{
			UpperBodyWeights[BoneInt] = 1.0f;
			continue;
		}

		// Check if ancestor is clavicle (arms only) or spine/neck/head (upper body)
		bool bUpperChild = false;
		bool bArmChild = false;
		FCompactPoseBoneIndex WalkIdx = InRequiredBones.GetParentBoneIndex(BoneIdx);
		int32 Guard = 0;
		while (WalkIdx.GetInt() != INDEX_NONE && Guard < 64)
		{
			if (WalkIdx == ClavL || WalkIdx == ClavR)
			{
				bArmChild = true;
				bUpperChild = true;
				break;
			}
			if (WalkIdx == Spine03Idx || WalkIdx == NeckIdx || WalkIdx == HeadIdx || WalkIdx == Spine02Idx)
			{
				bUpperChild = true;
				break;
			}
			WalkIdx = InRequiredBones.GetParentBoneIndex(WalkIdx);
			++Guard;
		}
		UpperBodyWeights[BoneInt] = bUpperChild ? 1.0f : 0.0f;
		ArmsOnlyWeights[BoneInt] = bArmChild ? 1.0f : 0.0f;
	}
}

void FPripyatSoldierAnimProxy::PreUpdate(UAnimInstance* InAnimInstance, float DeltaSeconds)
{
	FAnimInstanceProxy::PreUpdate(InAnimInstance, DeltaSeconds);

	UPripyatSoldierAnimInstance* Inst = Cast<UPripyatSoldierAnimInstance>(InAnimInstance);
	if (!Inst)
	{
		return;
	}

	Inst->AdvanceStateForProxy(DeltaSeconds);

	UAnimSequence* SafeFallback = (Inst->FallbackIdleSeq && IsValid(Inst->FallbackIdleSeq)) ? Inst->FallbackIdleSeq : nullptr;
	EvalBaseSeq = (Inst->BaseSeq && IsValid(Inst->BaseSeq)) ? Inst->BaseSeq : SafeFallback;
	EvalPrevBaseSeq = (Inst->PrevBaseSeq && IsValid(Inst->PrevBaseSeq)) ? Inst->PrevBaseSeq : nullptr;
	EvalUpperSeq = (Inst->UpperSeq && IsValid(Inst->UpperSeq)) ? Inst->UpperSeq : nullptr;
	EvalCarryGripSeq = (Inst->CarryGripSeq && IsValid(Inst->CarryGripSeq)) ? Inst->CarryGripSeq : SafeFallback;

	EvalBaseTime = Inst->BaseTime;
	EvalPrevBaseTime = Inst->PrevBaseTime;
	EvalBaseBlendAlpha = Inst->BaseBlendAlpha;

	EvalUpperTime = Inst->UpperTime;
	EvalUpperWeight = Inst->UpperWeight;
	EvalRifleGripWeight = Inst->bHoldRifleGrip ? Inst->RifleGripWeight : 0.f;

	EvalAimPitchDeg = Inst->AimPitchDeg;
	EvalLookYawDeg = Inst->LookYawDeg;
	bEvalFullDetailLod = Inst->bFullDetailLod;

	const FBoneContainer& ReqBones = GetRequiredBones();
	if (ReqBones.IsValid() && CachedNumBones != ReqBones.GetCompactPoseNumBones())
	{
		RebuildBoneCache(ReqBones);
	}
}

bool FPripyatSoldierAnimProxy::Evaluate(FPoseContext& Output)
{
	Output.ResetToRefPose();

	const UAnimSequence* ActiveBase = EvalBaseSeq ? EvalBaseSeq : EvalCarryGripSeq;
	if (!ActiveBase)
	{
		return true;
	}

	const FBoneContainer& BoneCont = Output.Pose.GetBoneContainer();
	if (!BoneCont.IsValid())
	{
		return true;
	}

	if (CachedNumBones != Output.Pose.GetNumBones())
	{
		RebuildBoneCache(BoneCont);
	}

	FAnimationPoseData BasePoseData(Output);
	ActiveBase->GetAnimationPose(BasePoseData, FAnimExtractContext(EvalBaseSeq ? EvalBaseTime : 0.f, false));

	if (EvalBaseSeq && EvalPrevBaseSeq && EvalBaseBlendAlpha < 0.995f)
	{
		FPoseContext PrevCtx(this);
		FAnimationPoseData PrevPoseData(PrevCtx);
		EvalPrevBaseSeq->GetAnimationPose(PrevPoseData, FAnimExtractContext(EvalPrevBaseTime, false));

		FPoseContext BlendedCtx(this);
		FAnimationPoseData BlendedData(BlendedCtx);
		FAnimationRuntime::BlendTwoPosesTogether(BasePoseData, PrevPoseData, EvalBaseBlendAlpha, BlendedData);
		Output.Pose.CopyBonesFrom(BlendedCtx.Pose);
		Output.Curve.CopyFrom(BlendedCtx.Curve);
	}

	if (EvalUpperSeq && EvalUpperWeight > 0.01f && UpperBodyWeights.Num() == Output.Pose.GetNumBones())
	{
		FPoseContext UpperCtx(this);
		FAnimationPoseData UpperData(UpperCtx);
		EvalUpperSeq->GetAnimationPose(UpperData, FAnimExtractContext(EvalUpperTime, false));

		const int32 NumW = UpperBodyWeights.Num();
		WorkingWeights.SetNumUninitialized(NumW);
		for (int32 wIdx = 0; wIdx < NumW; ++wIdx)
		{
			WorkingWeights[wIdx] = UpperBodyWeights[wIdx] * EvalUpperWeight;
		}

		FPoseContext LayerOut(this);
		FAnimationPoseData LayerOutData(LayerOut);
		FAnimationPoseData CurBaseData(Output);
		FAnimationRuntime::BlendTwoPosesTogetherPerBone(CurBaseData, UpperData, WorkingWeights, LayerOutData);
		Output.Pose.CopyBonesFrom(LayerOut.Pose);
		Output.Curve.CopyFrom(LayerOut.Curve);
	}
	else if (EvalRifleGripWeight > 0.01f && EvalCarryGripSeq && ArmsOnlyWeights.Num() == Output.Pose.GetNumBones())
	{
		FPoseContext GripCtx(this);
		FAnimationPoseData GripData(GripCtx);
		EvalCarryGripSeq->GetAnimationPose(GripData, FAnimExtractContext(0.f, false));

		const int32 NumG = ArmsOnlyWeights.Num();
		WorkingWeights.SetNumUninitialized(NumG);
		for (int32 gIdx = 0; gIdx < NumG; ++gIdx)
		{
			WorkingWeights[gIdx] = ArmsOnlyWeights[gIdx] * EvalRifleGripWeight;
		}

		FPoseContext GripOut(this);
		FAnimationPoseData GripOutData(GripOut);
		FAnimationPoseData CurBaseData(Output);
		FAnimationRuntime::BlendTwoPosesTogetherPerBone(CurBaseData, GripData, WorkingWeights, GripOutData);
		Output.Pose.CopyBonesFrom(GripOut.Pose);
		Output.Curve.CopyFrom(GripOut.Curve);
	}

	if (bEvalFullDetailLod && (FMath::Abs(EvalAimPitchDeg) > 0.8f || FMath::Abs(EvalLookYawDeg) > 0.8f))
	{
		const float PitchRad = FMath::DegreesToRadians(FMath::Clamp(EvalAimPitchDeg, -25.f, 65.f));
		const float YawRad = FMath::DegreesToRadians(FMath::Clamp(EvalLookYawDeg, -40.f, 40.f));

		// Soldier skeletal mesh faces +Y in component space (SK_YAW_OFFSET_DEG = -90),
		// so +X is left (pitching upward rotates +Y toward +Z), +Z is up (looking right rotates around +Z).
		const FVector AxisLeftCS(1.f, 0.f, 0.f);
		const FVector AxisUpCS(0.f, 0.f, 1.f);

		if (FMath::Abs(PitchRad) > 0.005f)
		{
			ApplyCSRotationToLocalBone(Output.Pose, BoneCont, Spine01Idx, FQuat(AxisLeftCS, PitchRad * 0.20f));
			ApplyCSRotationToLocalBone(Output.Pose, BoneCont, Spine02Idx, FQuat(AxisLeftCS, PitchRad * 0.30f));
			ApplyCSRotationToLocalBone(Output.Pose, BoneCont, Spine03Idx, FQuat(AxisLeftCS, PitchRad * 0.35f));
			ApplyCSRotationToLocalBone(Output.Pose, BoneCont, NeckIdx, FQuat(AxisLeftCS, PitchRad * 0.15f));
		}

		if (FMath::Abs(YawRad) > 0.005f)
		{
			ApplyCSRotationToLocalBone(Output.Pose, BoneCont, Spine02Idx, FQuat(AxisUpCS, YawRad * 0.20f));
			ApplyCSRotationToLocalBone(Output.Pose, BoneCont, Spine03Idx, FQuat(AxisUpCS, YawRad * 0.30f));
			ApplyCSRotationToLocalBone(Output.Pose, BoneCont, NeckIdx, FQuat(AxisUpCS, YawRad * 0.25f));
			ApplyCSRotationToLocalBone(Output.Pose, BoneCont, HeadIdx, FQuat(AxisUpCS, YawRad * 0.25f));
		}
	}

	return true;
}

UPripyatSoldierAnimInstance::UPripyatSoldierAnimInstance(const FObjectInitializer& ObjectInitializer)
	: Super(ObjectInitializer)
{
}

void UPripyatSoldierAnimInstance::NativeInitializeAnimation()
{
	Super::NativeInitializeAnimation();
	if (!HasAnyFlags(RF_ClassDefaultObject))
	{
		if (!FallbackIdleSeq && IsInGameThread())
		{
			FallbackIdleSeq = LoadObject<UAnimSequence>(nullptr, TEXT("/Game/Pripyat2009/P6Infantry/Anims/A_P6_GunIdle.A_P6_GunIdle"));
		}
		if (!CarryGripSeq)
		{
			CarryGripSeq = FallbackIdleSeq;
		}
		if (!BaseSeq && FallbackIdleSeq)
		{
			BaseSeq = FallbackIdleSeq;
			bBaseLoop = true;
		}
	}
}

void UPripyatSoldierAnimInstance::SetFallbackAndGripClips(UAnimSequence* InFallbackIdle, UAnimSequence* InCarryGrip)
{
	if (InFallbackIdle && IsValid(InFallbackIdle))
	{
		FallbackIdleSeq = InFallbackIdle;
		if (!BaseSeq)
		{
			BaseSeq = FallbackIdleSeq;
			bBaseLoop = true;
		}
	}
	if (InCarryGrip && IsValid(InCarryGrip))
	{
		CarryGripSeq = InCarryGrip;
	}
	else if (!CarryGripSeq)
	{
		CarryGripSeq = FallbackIdleSeq;
	}
}

void UPripyatSoldierAnimInstance::SetRifleGripCarry(bool bEnable, float Weight)
{
	bHoldRifleGrip = bEnable;
	RifleGripWeight = FMath::Clamp(Weight, 0.f, 1.f);
}

FAnimInstanceProxy* UPripyatSoldierAnimInstance::CreateAnimInstanceProxy()
{
	return new FPripyatSoldierAnimProxy(this);
}

void UPripyatSoldierAnimInstance::DestroyAnimInstanceProxy(FAnimInstanceProxy* InProxy)
{
	delete InProxy;
}

void UPripyatSoldierAnimInstance::SetBaseClip(UAnimSequence* Seq, bool bLoop, float PlayRate, float BlendDur, float StartTime)
{
	if (!Seq || !IsValid(Seq))
	{
		return;
	}
	if (BaseSeq == Seq)
	{
		bBaseLoop = bLoop;
		BasePlayRate = PlayRate;
		return;
	}
	PrevBaseSeq = BaseSeq;
	PrevBaseTime = BaseTime;
	bPrevBaseLoop = bBaseLoop;
	PrevBasePlayRate = BasePlayRate;

	BaseSeq = Seq;
	bBaseLoop = bLoop;
	BasePlayRate = PlayRate;
	if (StartTime >= 0.f)
	{
		BaseTime = StartTime;
	}
	else if (bLoop)
	{
		const float Len = Seq->GetPlayLength();
		BaseTime = (Len > 0.1f) ? FMath::FRandRange(0.f, FMath::Min(0.45f, Len * 0.5f)) : 0.f;
	}
	else
	{
		BaseTime = 0.f;
	}

	BaseBlendDur = FMath::Max(0.05f, BlendDur);
	BaseBlendAlpha = (PrevBaseSeq && IsValid(PrevBaseSeq) && BlendDur > 0.01f) ? 0.f : 1.f;
}

void UPripyatSoldierAnimInstance::PlayUpperOverlay(UAnimSequence* Seq, bool bLoop, float PlayRate, float Weight, float BlendInS, float BlendOutS)
{
	if (!Seq || !IsValid(Seq))
	{
		return;
	}
	if (UpperSeq != Seq || !bLoop)
	{
		UpperTime = 0.f;
	}
	UpperSeq = Seq;
	bUpperLoop = bLoop;
	UpperPlayRate = PlayRate;
	UpperTargetWeight = FMath::Clamp(Weight, 0.f, 1.f);
	UpperBlendInS = FMath::Max(0.03f, BlendInS);
	UpperBlendOutS = FMath::Max(0.05f, BlendOutS);
}

void UPripyatSoldierAnimInstance::ClearUpperOverlay(float BlendOutS)
{
	UpperTargetWeight = 0.f;
	UpperBlendOutS = FMath::Max(0.05f, BlendOutS);
}

void UPripyatSoldierAnimInstance::SetAimAndLod(float InAimPitchDeg, float InLookYawDeg, bool bInFullDetailLod)
{
	AimPitchDeg = FMath::Clamp(InAimPitchDeg, -25.f, 65.f);
	LookYawDeg = FMath::Clamp(InLookYawDeg, -40.f, 40.f);
	bFullDetailLod = bInFullDetailLod;
}

void UPripyatSoldierAnimInstance::AdvanceStateForProxy(float DeltaSeconds)
{
	const float Dt = FMath::Clamp(DeltaSeconds, 0.f, 0.12f);

	bool bDummyFinished = false;
	BaseTime = AdvanceAnimClock(BaseSeq, BaseTime, Dt, BasePlayRate, bBaseLoop, bDummyFinished);

	if (PrevBaseSeq && BaseBlendAlpha < 1.f)
	{
		PrevBaseTime = AdvanceAnimClock(PrevBaseSeq, PrevBaseTime, Dt, PrevBasePlayRate, bPrevBaseLoop, bDummyFinished);
		BaseBlendAlpha = FMath::Min(1.f, BaseBlendAlpha + Dt / FMath::Max(0.05f, BaseBlendDur));
		if (BaseBlendAlpha >= 0.999f)
		{
			BaseBlendAlpha = 1.f;
			PrevBaseSeq = nullptr;
		}
	}

	if (UpperSeq)
	{
		bool bUpperDone = false;
		UpperTime = AdvanceAnimClock(UpperSeq, UpperTime, Dt, UpperPlayRate, bUpperLoop, bUpperDone);
		if (bUpperDone)
		{
			UpperTargetWeight = 0.f;
		}

		if (UpperWeight < UpperTargetWeight)
		{
			UpperWeight = FMath::Min(UpperTargetWeight, UpperWeight + Dt / FMath::Max(0.03f, UpperBlendInS));
		}
		else if (UpperWeight > UpperTargetWeight)
		{
			UpperWeight = FMath::Max(UpperTargetWeight, UpperWeight - Dt / FMath::Max(0.05f, UpperBlendOutS));
		}

		if (UpperTargetWeight <= 0.001f && UpperWeight <= 0.005f)
		{
			UpperWeight = 0.f;
			UpperSeq = nullptr;
		}
	}
	else
	{
		UpperWeight = 0.f;
	}
}
